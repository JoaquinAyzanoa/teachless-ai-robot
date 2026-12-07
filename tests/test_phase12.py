import asyncio
import json
import subprocess

import pytest

from backend.app.domain.geometry_report import BuildProposal
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.worker import run_job
from backend.app.workflows.edit_selection import Intent, affect_target, edit, numeric_intent, pocket_change, verify_variant
from backend.app.workflows.publish import Publication, publish
from backend.app.agents.cad.reconstruct import build_model, measure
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
    ("floor-thickness", 2, 7, "min", ([28, 15, 7], [46, 25, 16])),
    ("offset-x", 0, 32, "min", ([32, 15, 12], [50, 25, 16])),
    ("offset-y", 1, 17, "min", ([28, 17, 12], [46, 27, 16])),
])
def test_pocket_dimensions_apply_their_own_axis_and_datum(parameter, axis, value, reference, expected):
    before = ((28, 15, 12), (46, 25, 16))
    result = pocket_change(([0, 0, 0], [78, 40, 16]),
                           {"pocket_bounds_mm": before, "parameter_id": parameter, "axis": axis}, value, reference)
    assert result == {"before": before, "after": expected}


def test_standalone_number_sets_the_selected_dimension():
    selected = {"value_mm": 6, "reference_options": ["max"]}
    assert affect_target(selected, numeric_intent("9"), "max") == (9, "max")
    assert affect_target(selected, numeric_intent("0,9 cm"), "max") == (9, "max")
    assert numeric_intent("Add 3 mm") is None
    with pytest.raises(ValueError, match="16 mm total height"):
        pocket_change([[0, 0, 0], [100, 40, 16]],
                      {"pocket_bounds_mm": [[12, 8, 10], [88, 32, 16]],
                       "parameter_id": "depth", "axis": 2}, 16, "max")


def test_recess_and_floor_thickness_move_together_with_through_holes(tmp_path):
    try:
        if subprocess.run(["podman", "image", "exists", "teachless-cad:local"],
                          capture_output=True, timeout=4).returncode:
            pytest.skip("Podman CAD image is unavailable")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    store = ArtifactStore(tmp_path)
    session = jobs.create_session({"cell_version": "cell-v3"})
    proposal = BuildProposal(parameters_mm={}, script="""
import cadquery as cq

def build(parameters):
    body = cq.Workplane("XY").box(100, 40, 16, centered=False)
    recess = cq.Workplane("XY", origin=(12, 8, 10)).box(76, 24, 6, centered=False)
    holes = cq.Workplane("XY").pushPoints([(32, 20), (68, 20)]).circle(4).extrude(10)
    return body.cut(recess).cut(holes)
""")

    def approve(result, job, kind):
        assert publish(jobs, job, result) == "completed"
        requested = next(item["payload"]["value"] for item in reversed(jobs.events(session))
                         if item["payload"].get("name") == "review.requested")
        assert requested["kind"] == kind
        jobs.decide(session, requested["review_id"], requested["revision_id"], "accept", None)
        return requested["revision_id"]

    async def scenario():
        jobs.submit(session, "source", "build_original", {}, None)
        first = jobs.claim()
        step, inputs = await build_model(store, first, "original", proposal)
        _, inspected = await measure(store, first, "inspect-original", step, "r1")
        drawing, mapping = await generate_drawing(store, first, step, "r1")
        plan = inputs / "approved-proposal.json"
        plan.write_text(proposal.model_dump_json())
        initial = Publication((drawing, mapping, store.seal(step, "r1", "step"),
                               store.seal(inspected / "report.json", "r1", "geometry_report"),
                               store.seal(plan, "r1", "cad_proposal")), "original_drawing")
        revision = approve(initial, first, "original_drawing")

        class Clarifier:
            async def complete(self, prompt, messages, tools):
                return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "clarify",
                                    "input": {"operation": "clarify", "clarification": "What depth should I use?"}}]

        jobs.submit(session, "ambiguous", "edit_parameter", {
            "mapping_id": mapping.id, "dimension_id": "dim-pocket-1-depth", "message": "Make it like before",
        }, revision)
        question_job = jobs.claim()
        unclear = await edit(jobs, store, question_job, Clarifier())
        assert not unclear.artifacts
        assert unclear.events == ({"type": "CUSTOM", "name": "chat.reply", "value": {
            "text": "What depth should I use?", "author": "cad", "clarification": True,
        }},)
        assert publish(jobs, question_job, unclear) == "completed"

        for field, value, depth, floor in (
            ("dim-pocket-1-depth", 9, 9, 7), ("dim-cylinder-1-depth", 8, 8, 8),
        ):
            jobs.submit(session, field, "edit_parameter", {
                "mapping_id": mapping.id, "dimension_id": field, "message": str(value),
            }, revision)
            job = jobs.claim()
            result = await run_job(jobs, store, job, provider=object())
            mapping = next(item for item in result.artifacts if item.kind == "drawing_map")
            layout = json.loads(store.path(mapping.path).read_text())
            dims = {d["dimension_id"]: d for d in layout["dimensions"]}
            assert dims["dim-pocket-1-depth"]["value_mm"] == pytest.approx(depth)
            for index in (1, 2):
                section = dims[f"dim-cylinder-{index}-depth"]
                assert section["parameter_id"] == "floor-thickness" and section["value_mm"] == pytest.approx(floor)
            report_file = next(item for item in result.artifacts if item.kind == "geometry_report")
            report = json.loads(store.path(report_file.path).read_text())
            assert report["size_mm"] == pytest.approx((100, 40, 16))
            bores = sorted((face for face in report["faces"] if face.get("through")),
                           key=lambda face: face["axis_origin"][0])
            assert [b["axis_origin"][0] for b in bores] == pytest.approx((32, 68))
            assert [b["axis_origin"][1] for b in bores] == pytest.approx((20, 20))
            assert [b["diameter_mm"] for b in bores] == pytest.approx((8, 8))
            assert publish(jobs, job, result) == "completed"
            variant = next(item["payload"]["value"] for item in reversed(jobs.events(session))
                           if item["payload"].get("name") == "variant.ready")
            assert variant["parent_revision"] == revision
            assert variant["base_revision"] == "r1"
            revision = variant["revision_id"]
            assert jobs.claim() is None
            with jobs.db.connect() as conn:
                assert jobs.session_row(conn, session)["active_revision"] == "r1"

        rules = jobs.decide_editing(session, revision, "finish")
        queued = jobs.claim()
        assert (queued.id, queued.operation, queued.source_revision) == (rules, "discover_rules", revision)

    asyncio.run(scenario())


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
