import asyncio
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

from fastapi.testclient import TestClient

from backend.app.api.catalog import service_jobs
from backend.app.api.main import app
from backend.app.agents.cad.reconstruct import measure
from backend.app.domain.geometry_report import BuildProposal
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Job
from backend.app.tools.drawing import generate_drawing
from backend.app.worker import run_job
from backend.app.workflows.publish import Publication, publish


@pytest.fixture
def cad_ready():
    try:
        if subprocess.run(["podman", "image", "exists", "teachless-cad:local"],
                          capture_output=True, timeout=4).returncode:
            pytest.skip("Podman CAD image is unavailable")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")


def test_section_dimensions_reference_the_actual_two_holes(tmp_path, cad_ready):
    store = ArtifactStore(tmp_path)
    job = Job("job", "session", None, 1, "test", {})
    step = ROOT / "fixtures/parts/housing/housing.step"
    svg, metadata = asyncio.run(generate_drawing(store, job, step, "r1"))
    var = json.loads(store.path(metadata.path).read_text())
    root = ET.parse(store.path(svg.path)).getroot()
    nodes = {node.get("id"): node for node in root.iter()}
    ids = set(nodes)
    diameters = [d for d in var["dimensions"] if d["parameter_id"] == "diameter"]
    assert {d["view_id"] for d in diameters} == {"section-1", "section-2"}
    assert [d["center_mm"][0] for d in diameters] == pytest.approx((25, 75))
    assert all(d["value_mm"] == pytest.approx(8) and d["dimension_id"] in ids for d in diameters)
    assert all(f"inspect-{d['dimension_id']}" in ids for d in diameters)
    assert var["revision_id"] == svg.revision
    assert var["sheet_version"] == 2
    pocket = {d["parameter_id"]: d for d in var["dimensions"] if d["feature_id"] == "pocket-1"}
    assert set(pocket) == {"length", "width", "depth", "offset-x", "offset-y"}
    assert pocket["width"]["value_mm"] == pytest.approx(24)
    assert len(pocket["width"]["selection_segments"]) == 2
    text_labels = {node.text for node in root.iter() if node.tag.endswith("text")}
    assert not {"REVISION", "GEOMETRY DRAWING"} & text_labels
    assert text_labels >= {
        "100", "40", "16", "⌀8", "76", "24", "10 DEEP", "Third angle",
    }
    assert nodes["view-front"].find("./{*}polyline[@stroke-dasharray]") is not None
    assert "hatch-section-1" in ids
    for dimension in var["dimensions"]:
        group = nodes[dimension["dimension_id"]]
        if dimension == pocket["depth"]:
            assert group.find("./{*}text").text == "10 DEEP"
            continue
        assert len(group.findall("./{*}line[@class='extension-line']")) == 2
        assert len(group.findall("./{*}polygon")) == 2


def test_redrawing_a_saved_sheet_keeps_the_approved_revision(monkeypatch, tmp_path, cad_ready):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    session = jobs.create_session(revision="approved")
    store = ArtifactStore(tmp_path)
    old = tmp_path / "drawing.svg"
    old_svg = ('<svg xmlns="http://www.w3.org/2000/svg"><text x="955">REVISION</text>'
               '<text x="955">aabbccdd</text><text x="843">mm</text>'
               '<text x="43">GEOMETRY DRAWING</text><text x="1007">ORTHOGRAPHIC VIEWS</text>'
               '<view id="inspect-dim-length" viewBox="0 0 230 160"/></svg>')
    old.write_text(old_svg)
    solid = tmp_path / "model.step"
    shutil.copyfile(ROOT / "fixtures/parts/housing/housing.step", solid)
    drawing = store.seal(old, "r1", "drawing")
    step = store.seal(solid, "r1", "step")
    with jobs.db.transaction() as conn:
        for artifact in (drawing, step):
            jobs.insert_artifact(conn, session, artifact)
    client = TestClient(app)
    source = f"/api/v1/sessions/{session}/artifacts/{drawing.id}"
    assert client.get(source).text == old_svg
    presentation = client.get(f"{source}?presentation=true")
    assert presentation.status_code == 200 and presentation.headers["content-type"] == "image/svg+xml"
    assert "REVISION" not in presentation.text and "aabbccdd" not in presentation.text
    assert "GEOMETRY DRAWING" not in presentation.text
    assert "ORTHOGRAPHIC VIEWS" in presentation.text
    assert "inspect-dim-length" in presentation.text and ">mm</" in presentation.text
    url = f"/api/v1/sessions/{session}/drawings/{drawing.id}/refresh"
    response = client.post(url)
    assert response.status_code == 202
    assert client.post(url).json() == response.json()
    other_session = jobs.create_session()
    assert client.post(f"/api/v1/sessions/{other_session}/drawings/{drawing.id}/refresh").status_code == 404

    job = jobs.claim()
    assert job.id == response.json()["job_id"]
    result = asyncio.run(run_job(jobs, store, job))
    assert publish(jobs, job, result) == "completed"
    with jobs.db.connect() as conn:
        assert jobs.session_row(conn, session)["active_revision"] == "approved"
    assert store.path(drawing.path).read_text() == old_svg
    value = result.events[0]["value"]
    assert value["original_id"] == drawing.id
    mapping = jobs.artifact(session, value["mapping_id"])
    assert json.loads(store.path(mapping["path"]).read_text())["revision_id"] == "r1"


def test_refreshed_pocket_width_edits_only_that_pocket_on_an_approved_sheet(monkeypatch, tmp_path, cad_ready):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs, store, client = service_jobs(), ArtifactStore(tmp_path), TestClient(app)
    session = jobs.create_session()
    url = f"/api/v1/sessions/{session}"

    async def scenario():
        jobs.submit(session, "original", "build_original", {}, None)
        first = jobs.claim()
        source = ROOT / "fixtures/parts/housing/housing.step"
        directory = store.attempt_dir(first.id, first.attempt)
        step = directory / "original.step"
        shutil.copyfile(source, step)
        _, inspection = await measure(store, first, "source", step, "r1")
        drawing, mapping = await generate_drawing(store, first, step, "r1")
        layout = json.loads(store.path(mapping.path).read_text())
        legacy = directory / "legacy.json"
        legacy.write_text(json.dumps({**layout, "sheet_version": 1,
                                      "dimensions": [d for d in layout["dimensions"] if not d.get("pocket_bounds_mm")]}))
        plan = directory / "proposal.json"
        source = (ROOT / "fixtures/parts/housing/build.py").read_text().split("if __name__")[0]
        source = source.replace("def build(length=100, left_diameter=8, right_diameter=8):",
                                "def build(p):\n    length, left_diameter, right_diameter = p['length'], 8, 8")
        plan.write_text(BuildProposal(script=source, parameters_mm={"length": 100}).model_dump_json())
        assets = (drawing, store.seal(legacy, "r1", "drawing_map"), store.seal(step, "r1", "step"),
                  store.seal(inspection / "report.json", "r1", "geometry_report"), store.seal(plan, "r1", "cad_proposal"))
        publish(jobs, first, Publication(assets, "original_drawing"))
        review = jobs.events(session)[-2]["payload"]["value"]["review_id"]
        jobs.decide(session, review, "r1", "accept", None)
        assert client.post(f"{url}/drawings/{drawing.id}/refresh").status_code == 202
        refresh = jobs.claim()
        refreshed = await run_job(jobs, store, refresh)
        assert publish(jobs, refresh, refreshed) == "completed"
        dim = "dim-pocket-1-width"
        mapping_id = refreshed.events[0]["value"]["mapping_id"]
        response = client.post(f"{url}/commands", json={"kind": "edit_parameter", "command_id": "width", "revision_id": "r1",
            "payload": {"mapping_id": mapping_id, "dimension_id": dim, "reference": "min", "message": "Set width to 26 mm"}})
        assert response.status_code == 202
        second = jobs.claim()

        class IntentProvider:
            async def complete(self, prompt, messages, tools):
                assert dim in messages[0]["content"]
                return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "width-intent",
                                     "input": {"operation": "set", "value": 26, "unit": "mm"}}]

        result = await run_job(jobs, store, second, IntentProvider())
        assert publish(jobs, second, result) == "completed"
        assert result.review_kind == "variant_drawing"
        variant = result.events[-1]["value"]
        assert (variant["dimension_id"], variant["before_mm"], variant["after_mm"]) == (dim, 24, 26)
        revised = jobs.artifact(session, variant["mapping_id"])
        original_values = {d["dimension_id"]: d["value_mm"] for d in layout["dimensions"]}
        final_values = {d["dimension_id"]: d["value_mm"] for d in json.loads(store.path(revised["path"]).read_text())["dimensions"]}
        assert final_values == pytest.approx({**original_values, dim: 26})

    asyncio.run(scenario())
