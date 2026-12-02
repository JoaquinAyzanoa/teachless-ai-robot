import asyncio
import json

import pytest

from backend.app.agents.reglas.discover import discover
from backend.app.domain.rules import Rule
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.tools.rule_evaluator import evaluate_rule, history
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
    session = jobs.create_session({"cell_version": "cell-v1"}, revision="v1")
    jobs.submit(session, "rule-job", "discover_rules", {}, "v1")
    job = jobs.claim()
    first, second = proposals()

    class Provider:
        async def complete(self, prompt, messages, tools):
            assert "hist-train-1" in messages[0]["content"]
            assert "hist-holdout" not in messages[0]["content"]
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "rule", "input": {
                "rules": [r.model_dump(mode="json") for r in (first, second)],
            }}]

    result = asyncio.run(discover(jobs, store, job, Provider(), [], "en"))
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
