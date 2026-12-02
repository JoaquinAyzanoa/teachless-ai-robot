import asyncio
import json
from itertools import product

import pytest
from fastapi.testclient import TestClient
from scipy.spatial.transform import Rotation

from backend.app.api.catalog import service_jobs
from backend.app.api.main import app
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.tools.cell import scenarios
from backend.app.tools.robotics.grasp_binding import grasps_for_pose, propose_grasps
from backend.app.workflows.publish import publish
from backend.app.workflows.reference_playback import prepare_step_simulation, preview_scenario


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
    mesh = box_mesh()
    proposals = propose_grasps(mesh)
    by_support = {(p.axis, p.end): p for p in proposals}
    base, left, right = (by_support[x] for x in ((2, 0), (1, 0), (1, 1)))
    assert base.support_faces == ("face-4",)
    assert [pair.faces for pair in base.pairs] == [("face-2", "face-3"), ("face-0", "face-1")]
    assert base.pairs[1].contact_points_mm == ((0, 20, 12), (78, 20, 12))
    assert base.pairs[1].width_mm == 78
    assert left.support_faces == ("face-2",)
    assert right.support_faces == ("face-3",)
    assert left.pairs[0].faces == right.pairs[0].faces == ("face-4", "face-5")
    for scenario in scenarios("cell-v2"):
        pairs = grasps_for_pose(proposals, scenario.pose.rotation)
        assert pairs[0].width_mm == (16 if scenario.orientation in {"left", "right"} else 40)
    assert grasps_for_pose(proposals, Rotation.from_euler("y", 90, degrees=True))[0].width_mm == 40
    assert not grasps_for_pose(proposals, Rotation.from_euler("y", 45, degrees=True))
    assert not grasps_for_pose(propose_grasps(box_mesh((120, 90, 16))), Rotation.identity())

    shifted = grasps_for_pose(propose_grasps(mesh, grasp_x_mm=28), Rotation.identity())
    assert len(shifted) == 1
    assert all(point[0] == 28 for point in shifted[0].contact_points_mm)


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
    assert not grasps_for_pose(propose_grasps(surface), Rotation.identity())


def test_original_upload_simulates_one_tilted_pose_with_bilateral_contact(tmp_path, monkeypatch):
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
        jobs.event(conn, session, {"type": "CUSTOM", "name": "mesh.ready", "value": {
            "artifact_id": mesh.id, "source_id": source.id, "revision_id": mesh.revision,
        }})
    refresh = {"kind": "refresh_reference", "command_id": "auto",
               "revision_id": None, "payload": {"artifact_id": source.id}}
    assert client.post(commands, json=refresh).status_code == 422
    jobs.submit(session, "message", "chat", {"message": "Draw the part", "artifact_id": source.id}, None)
    jobs.claim()
    assert client.post(commands, json=refresh).status_code == 202
    job = jobs.claim()
    result = asyncio.run(prepare_step_simulation(jobs, store, job))
    assert publish(jobs, job, result) == "completed"
    event, = result.events
    assert event["name"] == "reference.simulated"
    assert event["value"]["source_id"] == source.id
    row, = event["value"]["results"]
    artifact, = result.artifacts
    assert row["trajectory"] == artifact.id and row["scenario_id"] == "A-preview"
    assert 4 <= abs(row["yaw_deg"]) <= 8
    scenario, yaw_deg = preview_scenario(source.id, (78, 40, 16))
    assert row["initial_pose"] == scenario.pose.model_dump(mode="json") and yaw_deg == row["yaw_deg"]
    assert row["status"] == "passed" and row["grasp_transform"]
    assert row["centering"]["residual_angle_deg"] <= 1
    assert row["apertures_mm"]["close"] == pytest.approx(40, abs=.3)
    assert all(-1 <= gap <= 0 for gap in row["pad_gaps_mm"])
    playback = json.loads(store.path(artifact.path).read_text())
    assert {"close", "lift"} <= {frame["step"] for frame in playback["frames"]}
    with jobs.db.transaction() as conn:
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded", "value": {"artifact_id": "new-piece"}})
    assert client.post(commands, json=refresh).status_code == 422
