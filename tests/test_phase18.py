import asyncio
import hashlib

import pytest
from fastapi.testclient import TestClient
from neo4j.exceptions import ServiceUnavailable

from backend.app.api.main import app
from backend.app.domain.program import ProgramV1
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.graph import Graph
from backend.app.storage.jobs import Jobs
from backend.app.storage.project_evidence import project_pending
from backend.app.tools.cell import scenarios
from backend.app.workflows.compile_candidate import candidate
from backend.app.tools.robotics.grasp_binding import propose_grasps
from backend.app.workflows.publish import Publication, publish
from backend.app.workflows.reference_playback import reference_rules
from backend.app.workflows.release import all_scenarios_passed, prepare_release
from backend.app.workflows.validate_batch import validate_batch
from test_grasp_binding import box_mesh


def test_eight_distinct_passes_are_required():
    ids = [row.scenario_id for row in scenarios()]
    results = [{"scenario_id": row, "status": "passed"} for row in ids]
    assert all_scenarios_passed(ids, results)
    assert not all_scenarios_passed(ids, results[:-1])
    assert not all_scenarios_passed(ids, [*results[:-1], results[0]])
    assert not all_scenarios_passed(ids, [*results[:-1], {**results[-1], "status": "inconclusive"}])


def test_release_replays_all_scenarios_and_preserves_exact_bytes(tmp_path, monkeypatch):
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs, store = Jobs(Database(tmp_path / "session.sqlite")), ArtifactStore(tmp_path)
    session_id = jobs.create_session({"cell_version": "cell-v1"}, revision="v2")
    original_size = {"part.length": 100, "part.width": 40, "part.height": 16}
    size = {**original_size, "part.length": 120}
    proposal, _, formulas = candidate("set-id", "v2", reference_rules(), size, original_size)
    supports = propose_grasps(box_mesh(proposal.part_size_mm), grasp_x_mm=60)
    program = proposal.model_copy(update={"grasp_supports": supports})
    program_path = tmp_path / "candidate.json"
    program_path.write_text(program.model_dump_json())
    program_file = store.seal(program_path, program.revision, "program_candidate")
    jobs.submit(session_id, "compile", "compile_candidate", {}, "v2")
    job = jobs.claim()
    with jobs.db.transaction() as conn:
        for i, kind, revision in [(1, "original_drawing", "v1"), (2, "variant_drawing", "v2")]:
            conn.execute(
                "INSERT INTO reviews(id,session_id,revision,kind,artifact_ids_json,decision) VALUES(?,?,?,?,?,?)",
                (str(i), session_id, revision, kind, "[]", "accept"),
            )
        jobs.event(conn, session_id, {"type": "CUSTOM", "name": "rules.reviewed", "value": {
            "artifact_id": program.rule_set_id,
        }})
    for item in formulas.values():
        if "entry" in item:
            item["entry"] = {**item["entry"], "train": [], "holdout": []}
    evidence = tuple((f"calculation:{session_id}:{program.revision}:{p.point_id}", {
        "kind": "calculation", "session_id": session_id, "candidate_revision": program.revision,
        "geometry_revision": "v2", "program_id": program_file.id, "rule_set_id": "set-id",
        "geometry_report_id": "measure", "point": p.model_dump(mode="json"),
        "explanation": formulas[p.point_id],
    }) for p in program.points)
    publish(jobs, job, Publication((program_file,), evidence=evidence, events=(
        {"type": "CUSTOM", "name": "candidate.ready", "value": {
            "revision_id": program.revision, "artifact_id": program_file.id,
        }},
    )))

    graph = Graph("bolt://127.0.0.1:7687")
    try:
        try:
            graph.driver.verify_connectivity()
        except (OSError, ServiceUnavailable):
            with jobs.db.transaction() as conn:
                conn.execute("UPDATE evidence_outbox SET delivered=1")
        else:
            assert project_pending(jobs.db, graph) == len(program.points)
    finally:
        graph.close()
    simulation = jobs.claim()
    batch = asyncio.run(validate_batch(jobs, store, simulation))
    rows = batch.events[0]["value"]["results"]
    assert all_scenarios_passed([s.scenario_id for s in scenarios()], rows)
    assert all(row["centering"]["residual_angle_deg"] <= 1 and
               abs(row["centering"]["lateral_offset_mm"]) <= 1 for row in rows)
    assert all(all(-1 <= gap <= 0 for gap in row["pad_gaps_mm"]) for row in rows)
    publish(jobs, simulation, batch)
    replay = jobs.claim()
    release = asyncio.run(prepare_release(jobs, store, replay))
    publish(jobs, replay, release)
    review = release.events[0]["value"]
    action = {
        "command_id": "approve", "kind": "release", "revision_id": program.revision,
        "payload": {
            **{key: review[key] for key in ("review_id", "candidate_revision", "batch_id", "program_digest")},
            "decision": "accept", "comment": "Review <script>alert(1)</script>",
        },
    }
    client = TestClient(app)
    prefix = f"/api/v1/sessions/{session_id}"
    url = f"{prefix}/releases/{review['review_id']}"
    assert client.get(f"{url}/program").status_code == 409
    assert client.get(f"{prefix}/artifacts/{review['program_artifact_id']}").status_code == 404
    with jobs.db.transaction() as conn:
        conn.execute("UPDATE evidence_outbox SET delivered=0")
    assert client.post(f"{prefix}/commands", json=action).status_code == 409
    with jobs.db.transaction() as conn:
        conn.execute("UPDATE evidence_outbox SET delivered=1")
    assert client.post(f"{prefix}/commands", json=action).status_code == 202
    assert client.post(f"{prefix}/commands", json=action).status_code == 202
    response = client.get(f"{url}/program")
    assert response.status_code == 200
    assert response.headers["content-disposition"].endswith('"robot-program.json"')
    assert hashlib.sha256(response.content).hexdigest() == review["program_digest"]
    assert ProgramV1.model_validate_json(response.content) == program
    assert "Robot variant release" in client.get(f"{url}/report").text
    report = client.get(f"{url}/report?locale=de").text
    assert "Freigabe der Robotervariante" in report and "&lt;script&gt;" in report
    assert "Greifposition A · +8°" in report
    assert f'content="{program.revision}"' in report
    assert program.revision not in report.split("<h1>", 1)[1]
    assert client.get(f"{url}/program").content == response.content
    assert len([e for e in jobs.events(session_id) if e["payload"].get("name") == "release.decided"]) == 1
