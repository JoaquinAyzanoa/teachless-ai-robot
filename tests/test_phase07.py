from fastapi.testclient import TestClient

from backend.app.api.catalog import service_jobs
from backend.app.api.events import frame
from backend.app.api.main import app
from backend.app.storage.artifacts import ArtifactStore
from backend.app.workflows.publish import Publication, publish


def test_review_idempotency_staleness_and_event_cursor(monkeypatch, tmp_path):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    created = client.post("/api/v1/sessions", json={"robot_id": "arm-a", "program_id": "load-a"}).json()
    session = created["session_id"]
    jobs = service_jobs()
    jobs.submit(session, "job", "status_probe", {}, None)
    job = jobs.claim()
    store = ArtifactStore(tmp_path)
    svg = store.attempt_dir(job.id, job.attempt) / "drawing.svg"
    svg.write_text("<svg/>")
    publish(jobs, job, Publication((store.seal(svg, "r1", "drawing"),), "original"))
    snapshot = client.get(f"/api/v1/sessions/{session}").json()
    review = snapshot["events"][-2]["event"]["value"]
    action = {"command_id": "decision", "kind": "review", "revision_id": "r1", "payload": {
        "review_id": review["review_id"], "revision_id": "r1", "decision": "accept",
    }}
    endpoint = f"/api/v1/sessions/{session}/commands"
    assert client.post(endpoint, json=action).status_code == 202
    assert client.post(endpoint, json=action).status_code == 202
    reconnect = jobs.events(session, snapshot["last_seq"])
    assert len(reconnect) == 1
    assert frame(reconnect[0]).startswith(f"id: {reconnect[0]['seq']}\ndata: ")
    assert frame(reconnect[0]).endswith("\n\n")
    action["payload"]["decision"] = "reject"
    assert client.post(endpoint, json=action).status_code == 409


def test_artifacts_are_session_scoped_and_validated(monkeypatch, tmp_path):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    data = {"robot_id": "arm-a", "program_id": "load-a"}
    first, second = [client.post("/api/v1/sessions", json=data).json()["session_id"] for _ in range(2)]
    url = f"/api/v1/sessions/{first}/uploads"
    assert client.post(url, files={"file": ("file.step", b"wrong")}).status_code == 422
    reply = client.post(url, files={"file": ("file.step", b"ISO-10303-21;\n")})
    assert reply.status_code == 201
    artifact = reply.json()["artifact_id"]
    assert client.get(f"/api/v1/sessions/{first}/artifacts/{artifact}").content == b"ISO-10303-21;\n"
    assert client.get(f"/api/v1/sessions/{second}/artifacts/{artifact}").status_code == 404
