import asyncio
import json
import subprocess

import pytest

from backend.app.domain.geometry_report import BuildProposal
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.workflows.edit_selection import Intent, affect_target, edit, pocket_change, verify_variant
from backend.app.workflows.publish import Publication, publish
from backend.app.agents.cad.reconstruct import measure
from backend.app.tools.drawing import generate_drawing


def test_length_changes_from_the_chosen_reference_only():
    old = {"bounds_mm": [[0, 0, 0], [100, 40, 16]], "faces": []}
    variant = {"bounds_mm": [[0, 0, 0], [120, 40, 16]], "faces": []}
    selected = {"value_mm": 100, "feature_id": "body", "axis": 0,
                "reference_options": ["min", "max", "center"]}
    intent = Intent(operation="add", value=2, unit="cm")
    with pytest.raises(ValueError, match="fixed reference"):
        affect_target(selected, intent, None)
    value, reference = affect_target(selected, intent, "min")
    assert (value, reference) == (120, "min")
    assert verify_variant(old, variant, selected, value, reference) == []
    assert verify_variant(old, variant, selected, value, "center")


@pytest.mark.parametrize(("parameter", "axis", "value", "reference", "expected"), [
    ("length", 0, 20, "min", ([28, 15, 12], [48, 25, 16])),
    ("width", 1, 12, "center", ([28, 14, 12], [46, 26, 16])),
    ("depth", 2, 6, "max", ([28, 15, 10], [46, 25, 16])),
    ("offset-x", 0, 32, "min", ([32, 15, 12], [50, 25, 16])),
    ("offset-y", 1, 17, "min", ([28, 17, 12], [46, 27, 16])),
])
def test_pocket_dimensions_apply_their_own_axis_and_datum(parameter, axis, value, reference, expected):
    before = ((28, 15, 12), (46, 25, 16))
    result = pocket_change(([0, 0, 0], [78, 40, 16]),
                           {"pocket_bounds_mm": before, "parameter_id": parameter, "axis": axis}, value, reference)
    assert result == {"before": before, "after": expected}


def test_regeneration_changes_only_the_marked_hole(tmp_path):
    try:
        if subprocess.run(["podman", "image", "exists", "teachless-cad:local"],
                          capture_output=True, timeout=4).returncode:
            pytest.skip("Podman CAD image is unavailable")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    store = ArtifactStore(tmp_path)
    session = jobs.create_session({"cell_version": "cell-v1"})

    async def scenario():
        jobs.submit(session, "original", "build_original", {}, None)
        first = jobs.claim()
        original = ROOT / "fixtures/parts/housing/housing.step"
        scratch = store.attempt_dir(first.id, first.attempt)
        step = scratch / "original.step"
        step.write_bytes(original.read_bytes())
        _, folder = await measure(store, first, "original", step, "r1")
        drawing, mapping = await generate_drawing(store, first, step, "r1")
        initial = scratch / "proposal.json"
        constructor = (ROOT / "fixtures/parts/housing/build.py").read_text().split("if __name__")[0]
        signature = "def build(length=100, left_diameter=8, right_diameter=8):"
        source = constructor.replace(
            signature, "def build(p):\n    length, left_diameter, right_diameter = p['length'], p['shared'], p['shared']",
        )
        initial.write_text(BuildProposal(script=source, parameters_mm={"length": 100, "shared": 8}).model_dump_json())
        artifacts = (
            drawing, mapping, store.seal(step, "r1", "step"),
            store.seal(folder / "report.json", "r1", "geometry_report"),
            store.seal(initial, "r1", "cad_proposal"),
        )
        publish(jobs, first, Publication(artifacts, "original_drawing"))
        review = jobs.events(session)[-2]["payload"]["value"]["review_id"]
        jobs.decide(session, review, "r1", "accept", None)
        jobs.submit(session, "edit", "edit_parameter", {
            "mapping_id": mapping.id, "dimension_id": "dim-cylinder-1-diameter",
            "message": "Increase the selected hole by 2 mm",
        }, "r1")
        second = jobs.claim()

        class Provider:
            calls = 0

            async def complete(self, prompt, messages, tools):
                self.calls += 1
                if self.calls == 1:
                    args = {"operation": "add", "value": 2, "unit": "mm"}
                else:
                    if self.calls == 3:
                        assert "face-" in messages[0]["content"] and "previous attempt" in messages[0]["content"]
                    args = {
                        "script": constructor.replace(
                            signature, "def build(p):\n    length, left_diameter, right_diameter = p['length'], p['left'], p['right']",
                        ),
                        "parameters_mm": {"length": 100, "left": 10, "right": 10 if self.calls == 2 else 8},
                    }
                return "tool_use", [{"type": "tool_use", "name": "submit_result",
                                     "id": str(self.calls), "input": args}]
        provider = Provider()
        result = await edit(jobs, store, second, provider)
        assert provider.calls == 3
        assert publish(jobs, second, result) == "completed"
        map_row = next(x for x in result.artifacts if x.kind == "drawing_map")
        revised = json.loads(store.path(map_row.path).read_text())
        diameters = [d for d in revised["dimensions"] if d["parameter_id"] == "diameter"]
        assert [d["value_mm"] for d in diameters] == pytest.approx((10, 8))
        assert [d["center_mm"][0] for d in diameters] == pytest.approx((25, 75))
        assert result.review_kind == "variant_drawing"

    asyncio.run(scenario())
