import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from backend.app.api.catalog import service_jobs
from backend.app.api.main import app
from backend.app.domain.rules import Rule
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Conflict, Jobs
from backend.app.tools.rule_evaluator import evaluate_rule, history
from backend.app.worker import run_job
from backend.app.workflows.publish import publish
from backend.app.workflows.review_rules import review_rules


def proposals():
    center = Rule.model_validate({
        "rule_id": "center-x", "rule_revision": "r1", "target": "grasp.x", "frame": "part", "unit": "mm",
        "expr": {"op": "scale", "factor": .5, "arg": {"op": "field", "id": "part.length"}},
        "explanation": "Grasp centered on the length.",
    })
    approach = Rule.model_validate({
        "rule_id": "approach", "rule_revision": "r1", "target": "tray_approach.z", "frame": "tray",
        "unit": "mm", "expr": {"op": "add", "left": {"op": "field", "id": "part.height"},
                              "right": {"op": "constant", "value_mm": 35}},
        "explanation": "Height plus clearance offset.",
    })
    return center, approach


def test_formulas_fit_baseline_with_named_exception():
    center, approach = proposals()
    found = evaluate_rule(center, history("train"))
    assert [row["expected_mm"] for row in found[:3]] == [40, 50, 60]
    rejected = [row for row in evaluate_rule(approach, history("train")) if not row["passed"]]
    assert [row["program_id"] for row in rejected] == ["hist-train-5"]
    holdout = history("holdout")
    assert all(row["passed"] for row in evaluate_rule(center, holdout))
    holdout[0]["points"]["grasp.x"]["value_mm"] += 1
    assert not evaluate_rule(center, holdout)[0]["passed"]


def test_review_does_not_send_holdout_to_the_agent_or_accept_rejected_rules(tmp_path):
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    store = ArtifactStore(tmp_path)
    session = jobs.create_session({"cell_version": "cell-v1", "locale": "en"}, revision="original")
    with jobs.db.transaction() as conn:
        conn.execute("INSERT INTO reviews(id,session_id,revision,source_revision,kind,artifact_ids_json) VALUES(?,?,?,?,?,?)",
                     ("variant", session, "v1", "original", "variant_drawing", "[]"))
    jobs.decide(session, "variant", "v1", "accept", None)
    assert jobs.claim() is None
    jobs.decide_editing(session, "v1", "finish")
    job = jobs.claim()
    first, second = proposals()

    class Provider:
        async def complete(self, prompt, messages, tools):
            assert "hist-train-1" in messages[0]["content"]
            assert "hist-holdout" not in messages[0]["content"]
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "rule", "input": {
                "rules": [r.model_dump(mode="json") for r in (first, second)],
            }}]

    result = asyncio.run(run_job(jobs, store, job, Provider()))
    publish(jobs, job, result)
    proposed = result.events[-1]["value"]
    payload = {
        "artifact_id": proposed["artifact_id"], "review_id": proposed["review_id"],
        "decisions": [
            {"rule_id": "center-x", "rule_revision": "r1", "status": "reject", "reason": "Check asymmetric grip"},
            {"rule_id": "approach", "rule_revision": "r1", "status": "accept"},
        ],
    }
    jobs.submit(session, "review", "review_rules", payload, "v1")
    review_job = jobs.claim()
    reviewed = review_rules(jobs, store, review_job)
    assert reviewed.events[0]["value"]["accepted"] == ["approach"]
    stored = json.loads(store.path(reviewed.artifacts[0].path).read_bytes())
    assert stored["decisions"][0]["decision"]["reason"] == "Check asymmetric grip"
    publish(jobs, review_job, reviewed)
    with pytest.raises(ValueError, match="out of date"):
        review_rules(jobs, store, review_job)


def test_confirming_edits_approves_only_the_latest_draft_and_enqueues_rules_once(monkeypatch, tmp_path):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    session = jobs.create_session(revision="original")
    api = TestClient(app)
    url = f"/api/v1/sessions/{session}/commands"

    def variant(revision, parent, **extra):
        with jobs.db.transaction() as conn:
            conn.execute("""INSERT INTO reviews(id,session_id,revision,source_revision,kind,artifact_ids_json)
                          VALUES(?,?,?,?,?,?)""", (revision, session, revision, parent, "variant_drawing", "[]"))
            jobs.event(conn, session, {"type": "CUSTOM", "name": "variant.ready", "value": {
                "revision_id": revision, "parent_revision": parent, **extra,
            }})

    def choose(revision, decision, id="choice"):
        return api.post(url, json={"kind": "editing_decision", "command_id": id, "revision_id": revision,
                                   "payload": {"decision": decision}})

    variant("v1", "original")
    assert choose("original", "finish").status_code == 409
    edit_id = jobs.submit(session, "edit-again", "edit_parameter", {}, "v1")
    assert choose("v1", "finish").status_code == 409
    jobs.cancel(session, edit_id)
    variant("v2", "v1", base_revision="original")
    assert choose("v1", "finish").status_code == 409
    comment = api.post(url, json={"kind": "review", "command_id": "comment", "revision_id": "v2",
                                  "payload": {"review_id": "v2", "revision_id": "v2", "decision": "comment",
                                              "comment": "Check the pocket offset"}})
    assert comment.status_code == 202
    assert comment.json()["active_revision"] == "original"
    with pytest.raises(Conflict, match="stale"):
        jobs.submit(session, "old-drawing", "edit_parameter", {}, "v1")
    assert jobs.claim() is None
    first = choose("v2", "finish")
    assert first.status_code == 202
    assert choose("v2", "finish", "duplicate").json() == first.json()
    job = jobs.claim()
    assert (job.id, job.operation, job.source_revision) == (first.json()["job_id"], "discover_rules", "v2")
    assert jobs.claim() is None
    choices = [item["payload"]["value"] for item in jobs.events(session) if item["payload"].get("name") == "editing.decided"]
    assert choices == [{"decision": "finish", "revision_id": "v2"}]
    accepted = [item["payload"]["value"]["revision_id"] for item in jobs.events(session)
                if item["payload"].get("name") == "review.decided" and item["payload"]["value"]["decision"] == "accept"]
    assert accepted == ["v2"]


def test_a_legacy_queued_rule_analysis_requires_explicit_confirmation(tmp_path):
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    session = jobs.create_session(revision="variant")
    jobs.submit(session, "rules:variant", "discover_rules", {}, "variant")
    job = jobs.claim()
    result = asyncio.run(run_job(jobs, ArtifactStore(tmp_path), job))
    assert not result.events
    assert "finish editing" in result.detail
