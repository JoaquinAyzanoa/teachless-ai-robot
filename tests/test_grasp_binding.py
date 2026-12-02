import asyncio
import json
from itertools import product

import pytest
from fastapi.testclient import TestClient

from backend.app.api.catalog import service_jobs
from backend.app.api.main import app
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.tools.robotics.grasp_binding import propose_grasps
from backend.app.workflows.publish import publish
from backend.app.workflows.reference_playback import original_playback


def box_mesh(size=(78, 40, 16)):
    origin = (10, -5, 2)
    end = tuple(a + b for a, b in zip(origin, size))
    vertices = list(product(*zip(origin, end)))
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1),
             (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return {
        "bounds_mm": (origin, end), "vertices": [v for point in vertices for v in point],
        "indices": [v for a, b, c, d in quads for v in (a, b, c, a, c, d)],
        "faces": [{"face_id": f"face-{i}", "start": i * 2, "count": 2} for i in range(len(quads))],
    }


def test_grasp_faces_are_exterior_opposite_and_depend_on_support():
    base, left, right = propose_grasps(box_mesh())
    assert base.support_faces == ("face-4",)
    assert [pair.faces for pair in base.pairs] == [("face-2", "face-3"), ("face-0", "face-1")]
    assert base.pairs[1].contact_points_mm == ((0, 20, 12), (78, 20, 12))
    assert base.pairs[1].width_mm == 78
    assert left.support_faces == ("face-2",)
    assert right.support_faces == ("face-3",)
    assert left.pairs[0].faces == right.pairs[0].faces == ("face-4", "face-5")
    assert not propose_grasps(box_mesh((120, 90, 16)))[0].pairs


def test_proposal_rejects_bbox_overlap_without_a_shared_contact():
    # Projected triangles have overlapping bounding boxes but are separated diagonally.
    points = [(0, 0, 0), (0, 10, 0), (0, 0, 4),
              (78, 10, 4), (78, 10, 1), (78, 4, 4),
              (0, 10, 0), (78, 0, 0), (0, 0, 0)]
    surface = {
        "bounds_mm": ((0, 0, 0), (78, 10, 4)), "vertices": [v for point in points for v in point],
        "indices": list(range(9)),
        "faces": [{"face_id": f"face-{i}", "start": i, "count": 1} for i in range(3)],
    }
    assert not propose_grasps(surface)[0].pairs


def test_confirming_corrected_faces_changes_robot_aperture_and_records_revision(tmp_path, monkeypatch):
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    jobs, store = service_jobs(), ArtifactStore(tmp_path)
    session = client.post("/api/v1/sessions", json={"robot_id": "arm-a", "program_id": "load-a"}).json()["session_id"]
    commands = f"/api/v1/sessions/{session}/commands"
    source_path = tmp_path / "custom.step"
    source_path.write_text("custom STEP")
    source = store.seal(source_path, "upload", "step")
    mesh_path = tmp_path / "mesh.json"
    mesh_path.write_text(json.dumps(box_mesh()))
    mesh = store.seal(mesh_path, "geometry-test", "mesh")
    with jobs.db.transaction() as conn:
        for artifact in (source, mesh):
            jobs.insert_artifact(conn, session, artifact)
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded", "value": {"artifact_id": source.id}})
    jobs.submit(session, "propose", "simulate_reference", {"artifact_id": mesh.id, "source_id": source.id}, None)
    job = jobs.claim()
    proposed = asyncio.run(original_playback(jobs, store, job))
    publish(jobs, job, proposed)
    assert not proposed.artifacts
    payload = {"artifact_id": mesh.id, "mesh_revision": mesh.revision, "support": "base0"}

    def send(command_id, **values):
        return client.post(commands, json={"kind": "simulate_reference", "command_id": command_id,
                                           "payload": {**payload, **values}, "revision_id": None})

    assert send("wrong-revision", mesh_revision="other", grasp_faces=["face-0", "face-1"]).status_code == 409
    assert send("adjacent", grasp_faces=["face-0", "face-2"]).status_code == 422
    assert send("identical", grasp_faces=["face-1", "face-1"]).status_code == 422
    assert send("accepted", grasp_faces=["face-1", "face-0"]).status_code == 202
    job = jobs.claim()
    result = asyncio.run(original_playback(jobs, store, job))
    publish(jobs, job, result)
    binding, trajectory = result.artifacts
    evidence = json.loads(store.path(binding.path).read_text())
    playback = json.loads(store.path(trajectory.path).read_text())
    assert (evidence["revision_id"], evidence["mesh_id"]) == (mesh.revision, mesh.id)
    assert evidence["grasp_faces"] == ["face-0", "face-1"]
    assert playback["status"] == "passed", playback["diagnostic"]
    assert playback["apertures_mm"]["close"] == pytest.approx(78, abs=.01)
    assert playback["grasp_transform"]["child"] == "part"
    assert result.events[-1]["value"]["binding_id"] == binding.id
    refresh = {"kind": "refresh_reference", "command_id": "new-trajectory",
               "revision_id": None, "payload": {"artifact_id": trajectory.id}}
    assert client.post(commands, json=refresh).status_code == 202
    replay = jobs.claim()
    assert replay.operation == "simulate_reference"
    assert replay.payload == {**payload, "grasp_faces": ["face-0", "face-1"]}
    with jobs.db.transaction() as conn:
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded", "value": {"artifact_id": "new-piece"}})
    assert send("stale", grasp_faces=["face-0", "face-1"]).status_code == 422
    assert client.post(commands, json=refresh).status_code == 422
