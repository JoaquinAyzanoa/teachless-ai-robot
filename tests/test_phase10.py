import json
from pathlib import Path
import subprocess

import pytest

from backend.app.infra.cad_runner import run_cad

ROOT = Path(__file__).resolve().parents[1]


def test_real_cad_report_identifies_omitted_wrong_and_added_geometry(tmp_path):
    try:
        podman = subprocess.run(
            ["podman", "image", "exists", "teachless-cad:local"], capture_output=True, timeout=4,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    if podman.returncode:
        pytest.skip("Run scripts/setup before running the STEP integration test")
    inputs, outputs = tmp_path / "input", tmp_path / "output"
    inputs.mkdir()
    outputs.mkdir()
    for source in ("compare.py", "inspect_shape.py"):
        (inputs / source).write_bytes((ROOT / "runners/cad" / source).read_bytes())
    (inputs / "compare_cases.py").write_text("""
import json
from pathlib import Path
import cadquery as cq
from compare import compare
from inspect_shape import describe

def housing(left):
    result = cq.Workplane("XY").box(50, 40, 16, centered=(False, False, False))
    for x, diameter in [(12, left), (34, 8)]:
        if diameter:
            result = result.cut(cq.Workplane("XY").center(x, 20).circle(diameter / 2).extrude(16))
    return result.val()

reference = housing(8)
missing = compare(reference, housing(None), .1)
assert not missing["passed"] and missing["complete"]
assert any(d["reason"] == "missing-cylinder" for d in missing["discrepancies"])
changed = compare(reference, housing(9), .1)
assert not changed["passed"] and changed["complete"]
assert any(d["reason"] == "diameter_mm" and abs(d["actual_mm"] - d["expected_mm"] - 1) < 1e-8
           for d in changed["discrepancies"])
assert abs(changed["source_to_model"]["distance_mm"] - .5) < .02
projection = cq.Workplane("XY").box(5, 5, 3).translate((25,20,16)).val()
added = compare(reference, reference.fuse(projection), .1)
assert not added["passed"] and added["model_to_source"]["distance_mm"] > 1
identical = compare(reference, housing(8), .1)
assert identical["passed"], identical
within_tolerance = compare(reference, housing(8.04), .1)
assert within_tolerance["passed"], within_tolerance

for depth in (5, 10):
    part = cq.Workplane("XY").box(100, 40, 16, centered=False)
    pocket = cq.Workplane("XY", origin=(12, 8, 10)).box(76, 24, 6, centered=False)
    drill = cq.Workplane("XY", origin=(30, 20, 10 - depth)).circle(4).extrude(depth)
    sketch = describe(part.cut(pocket).cut(drill).val(), sketch=True)
    floor, = sketch["pockets"]
    assert floor["bounds_mm"] == [[12, 8, 10], [88, 32, 10]], floor
    bore, = [face for face in sketch["faces"] if face["kind"] == "CYLINDER"]
    assert abs(bore["depth_mm"] - depth) < 1e-6, bore
    assert bore["through"] == (depth == 10), bore

Path("/output/check.json").write_text(json.dumps({"changed":changed["discrepancies"]}))
""")
    try:
        run_cad(inputs, outputs, "compare_cases.py")
    except subprocess.CalledProcessError as error:
        pytest.fail(error.stderr or error.stdout)
    assert json.loads((outputs / "check.json").read_text())["changed"]


def test_sketch_comparison_uses_independent_named_measures():
    from backend.app.agents.cad.reconstruct import sketch_differences
    from backend.app.domain.geometry_report import BuildProposal
    from backend.app.domain.sketch import Sketch

    sketch = Sketch.model_validate({
        "views": ["front"],
        "observations": [{"kind": "numeric", "field_id": "length", "feature_id": "body",
                          "label": "Length", "value": 2, "unit": "cm",
                          "region": {"xmin": .1, "xmax": .9, "ymin": .1, "ymax": .2}}],
    })
    plan = BuildProposal.model_validate({
        "script": "unused", "parameters_mm": {"length": 20},
        "bindings": [{"field_id": "length", "measure": "extent", "axis": 0}],
    })
    assert not sketch_differences(sketch, plan, {"size_mm": [20.05, 2, 1], "faces": []})
    difference = sketch_differences(sketch, plan, {"size_mm": [21, 2, 1], "faces": []})[0]
    assert (difference["expected_mm"], difference["actual_mm"]) == (20, 21)


def test_sketch_comparison_verifies_an_individual_hole_coordinate():
    from backend.app.agents.cad.reconstruct import sketch_differences
    from backend.app.domain.geometry_report import BuildProposal
    from backend.app.domain.sketch import Sketch

    sketch = Sketch.model_validate({
        "views": ["top"],
        "observations": [{"kind": "numeric", "field_id": "left-x", "feature_id": "left",
                          "label": "Left axis X", "value": 25, "unit": "mm",
                          "region": {"xmin": .1, "xmax": .9, "ymin": .1, "ymax": .2}}],
    })
    plan = BuildProposal.model_validate({
        "script": "unused", "parameters_mm": {},
        "bindings": [{"field_id": "left-x", "measure": "cylinder-coordinate",
                      "axis": 0, "centre_mm": [25, 20, 13]}],
    })
    left = {"kind": "CYLINDER", "center": [25, 20, 13], "axis": [0, 0, 1],
            "axis_origin": [25, 20, 16]}
    right = {"kind": "CYLINDER", "center": [75, 20, 12], "axis": [0, 0, 1],
             "axis_origin": [75, 20, 16]}
    assert not sketch_differences(sketch, plan, {"faces": [left, right]})
    assert sketch_differences(sketch, plan, {"faces": [right]})[0]["actual_mm"] is None
    wrong = sketch.model_copy(update={"observations": (sketch.observations[0].model_copy(update={"value": 26}),)})
    diff, = sketch_differences(wrong, plan, {"faces": [left, right]})
    assert (diff["expected_mm"], diff["actual_mm"]) == (26, 25)


def test_sketch_compares_a_pocket_and_a_hole_through_its_floor():
    from backend.app.agents.cad.reconstruct import sketch_differences
    from backend.app.domain.geometry_report import BuildProposal
    from backend.app.domain.sketch import Sketch

    fields = [
        ("pocket_length", "recess", "numeric", {"value": 76, "unit": "mm"}),
        ("pocket_offset", "recess", "numeric", {"value": 12, "unit": "mm"}),
        ("hole", "bore", "through", {}),
    ]
    sketch = Sketch.model_validate({"views": ["section"], "observations": [
        {"field_id": name, "feature_id": feature, "label": name, "kind": kind, **value,
         "region": {"xmin": .1, "xmax": .9, "ymin": .1, "ymax": .2}}
        for name, feature, kind, value in fields
    ]})
    plan = BuildProposal.model_validate({"script": "unused", "parameters_mm": {}, "bindings": [
        {"field_id": "pocket_length", "measure": "pocket-extent", "axis": 0, "centre_mm": [50, 20, 10]},
        {"field_id": "pocket_offset", "measure": "pocket-offset", "axis": 0,
         "datum": "min", "centre_mm": [50, 20, 10]},
        {"field_id": "hole", "measure": "cylinder-depth", "axis": 2, "centre_mm": [30, 20, 5]},
    ]})
    face = {"kind": "CYLINDER", "center": [30.5, 20, 5], "axis_midpoint": [30, 20, 5],
            "axis": [0, 0, 1], "depth_mm": 10, "through": True}
    inventory = {"size_mm": [100, 40, 16], "bounds_mm": [[0, 0, 0], [100, 40, 16]],
                 "faces": [face], "pockets": [{"bounds_mm": [[12, 8, 10], [88, 32, 10]], "opening": "max"}]}
    assert not sketch_differences(sketch, plan, inventory)
    face["through"] = False
    inventory["pockets"][0]["bounds_mm"][1][0] = 86
    issues = sketch_differences(sketch, plan, inventory)
    assert [(issue["field_id"], issue["reason"]) for issue in issues] == [
        ("pocket_length", "measure-unverified"), ("pocket_offset", "measure-unverified"),
        ("hole", "through-hole-unverified"),
    ]


def test_step_upload_previews_and_chat_starts_a_verified_drawing(tmp_path, monkeypatch):
    import asyncio

    from fastapi.testclient import TestClient

    from backend.app.api.catalog import service_jobs
    from backend.app.api.main import app
    from backend.app.storage.artifacts import ArtifactStore
    from backend.app.worker import run_job
    from backend.app.workflows.publish import publish

    try:
        if subprocess.run(["podman", "image", "exists", "teachless-cad:local"],
                          capture_output=True, timeout=4).returncode:
            pytest.skip("Podman CAD image is unavailable")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("Podman CAD image is unavailable")
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    jobs, store = service_jobs(), ArtifactStore(tmp_path)
    session = jobs.create_session({"cell_version": "cell-v1"}, revision="previous")
    url = f"/api/v1/sessions/{session}"
    step = (ROOT / "fixtures/parts/housing/housing.step").read_bytes()
    uploaded = client.post(f"{url}/uploads", files={"file": ("source.step", step)})
    assert uploaded.status_code == 201
    preview = jobs.claim()
    assert preview.operation == "preview_step"
    assert publish(jobs, preview, asyncio.run(run_job(jobs, store, preview))) == "completed"
    assert jobs.claim() is None
    original = client.get(url).json()
    assert [item["event"].get("name") for item in original["events"] if item["event"]["type"] == "CUSTOM"] == [
        "artifact.uploaded", "job.queued", "mesh.ready",
    ]
    source_id = uploaded.json()["artifact_id"]
    request = {
        "kind": "chat", "command_id": "start-cad", "revision_id": "previous",
        "payload": {"message": "Draw the original part", "artifact_id": source_id},
    }
    sent = client.post(f"{url}/commands", json=request)
    assert sent.status_code == 202
    assert client.post(f"{url}/commands", json=request).json() == sent.json()
    job = jobs.claim()
    assert job.id == sent.json()["job_id"] and job.operation == "chat" and job.source_revision == "previous"

    class CADProvider:
        count = 0
        executed_source = ""

        async def complete(self, prompt, messages, tools):
            self.count += 1
            if self.count > 1:
                assert "diameter_mm" in messages[0]["content"] and "Previous measured diagnosis" in messages[0]["content"]
            source = (ROOT / "fixtures/parts/housing/build.py").read_text().split('if __name__')[0]
            args = {
                "script": source.replace(
                    "def build(length=100, left_diameter=8, right_diameter=8):",
                    "def build(p):\n    length, left_diameter, right_diameter = p['length'], p['left'], p['right']",
                ),
                "parameters_mm": {"length": 100, "left": 9 if self.count == 1 else 8, "right": 8},
            }
            self.executed_source = args["script"]
            return "tool_use", [{"type": "tool_use", "name": "submit_result",
                                 "id": f"build-{self.count}", "input": args}]

    provider = CADProvider()
    result = asyncio.run(run_job(jobs, store, job, provider))
    assert provider.count == 2
    assert publish(jobs, job, result) == "completed"
    reconstruction = result.events[0]["value"]
    assert reconstruction["passed"]
    proposal = client.get(f"{url}/artifacts/{reconstruction['cad_proposal']}")
    assert proposal.status_code == 200 and proposal.headers["content-type"] == "application/json"
    assert proposal.json()["script"] == provider.executed_source
    assert proposal.json()["parameters_mm"] == {"length": 100, "left": 8, "right": 8}
    drawing = result.events[-1]["value"]
    assert drawing["auto_open"] and drawing["requested_in_chat"] and drawing["source_id"] == source_id
    playback = jobs.claim()
    assert playback.operation == "prepare_step_simulation"
    assert playback.payload == {"artifact_id": source_id} and jobs.claim() is None
    assert client.get(f"{url}/artifacts/{drawing['drawing_id']}").status_code == 200
    snapshot = client.get(url).json()
    assert snapshot["active_revision"] == "previous"
    activities = [item["event"] for item in snapshot["events"] if item["event"].get("name") in {"chat.message", "cad.stage"}]
    assert activities[0]["value"] == {"text": "Draw the original part", "artifact_id": source_id}
    assert [event["value"]["stage"] for event in activities[1:]] == [
        "assigned", "measuring", "planning", "building", "verifying", "planning", "building", "verifying", "drawing",
    ]
    review, = [item["event"]["value"] for item in snapshot["events"]
               if item["event"].get("name") == "review.requested"]
    assert review["kind"] == "original_drawing" and review["revision_id"] == drawing["revision_id"]
    assert review["source_id"] == drawing["source_id"]
    client.post(f"{url}/uploads", files={"file": ("new.step", step)})
    decision = client.post(f"{url}/commands", json={
        "kind": "review", "command_id": "obsolete-drawing", "revision_id": review["revision_id"],
        "payload": {"review_id": review["review_id"], "revision_id": review["revision_id"], "decision": "accept"},
    })
    assert decision.status_code == 409
