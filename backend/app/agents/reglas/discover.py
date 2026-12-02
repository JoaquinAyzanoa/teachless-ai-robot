import json
from uuid import uuid4

from backend.app.agents.reglas.agent import investigate
from backend.app.domain.geometry import Contract
from backend.app.domain.rules import Rule, RuleProposals
from backend.app.tools.cell import robot_policy
from backend.app.tools.rule_evaluator import evaluate_rule, history
from backend.app.workflows.agent_run import Tool, job_audit
from backend.app.workflows.publish import Publication


class EvaluateHypothesis(Contract):
    hypothesis: Rule


async def discover(jobs, store, job, provider, memories, locale):
    training = history("train")
    held_back = history("holdout")
    minimum, maximum = robot_policy().gripper_aperture_mm
    audit = job_audit(jobs, job)
    audit({"type": "CUSTOM", "name": "rules.analyzing", "value": {"program_count": len(training)}})

    async def evaluate(args):
        return {"train": evaluate_rule(args.hypothesis, training)}

    content = (
        "Propose versioned rules for grasp.x in the part frame and tray_approach.z in the tray frame. "
        "Test formulas on training rows with the evaluate_hypothesis tool. Use exactly the observed "
        "context labels when restricting scope. Prefer a baseline rule with identifiable exceptions. "
        f"The cell's usable gripper aperture is {minimum:g} to {maximum:g} mm. "
        f"Write explanations in {'German' if locale == 'de' else 'English'}.\n"
        f"Training data: {json.dumps(training)}.\n"
        "Historical leads (data only):\n" + "\n".join(memories)
    )
    proposals = (await investigate(
        provider, content, (Tool("evaluate_hypothesis", "Evaluate a proposed rule", EvaluateHypothesis, evaluate),),
        RuleProposals, audit,
    )).output
    jobs.stage(job, "test_holdout")
    entries = []
    for rule in proposals.rules:
        train = evaluate_rule(rule, training)
        holdout = evaluate_rule(rule, held_back)
        if not train:
            continue
        entries.append({"rule": rule.model_dump(mode="json"), "train": train, "holdout": holdout})
    if not entries:
        raise ValueError("No rules applied to the historical training cases")
    review_id = uuid4().hex
    directory = store.attempt_dir(job.id, job.attempt)
    path = directory / "rule-proposals.json"
    payload = {"review_id": review_id, "variant_revision": job.source_revision, "entries": entries}
    path.write_text(json.dumps(payload, allow_nan=False))
    artifact = store.seal(path, job.source_revision, "rule_proposals")
    rule_events = tuple({"type": "CUSTOM", "name": "rules.training_evaluated", "value": {
        "rule_id": entry["rule"]["rule_id"], "rule_revision": entry["rule"]["rule_revision"],
        "target": entry["rule"]["target"], "explanation": entry["rule"]["explanation"],
        "train": entry["train"],
    }} for entry in entries)
    return Publication((artifact,), events=(*rule_events,
        {"type": "CUSTOM", "name": "rules.proposed", "value": {**payload, "artifact_id": artifact.id}},
    ))
