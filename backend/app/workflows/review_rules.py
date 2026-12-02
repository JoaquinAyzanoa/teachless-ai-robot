import json

from backend.app.domain.rules import ReviewRules
from backend.app.workflows.publish import Publication


def review_rules(jobs, store, job):
    request = ReviewRules.model_validate(job.payload)
    artifact = jobs.artifact(job.session_id, request.artifact_id)
    if artifact["kind"] != "rule_proposals" or artifact["revision"] != job.source_revision:
        raise ValueError("Rule review is for another variant")
    proposals = json.loads(store.path(artifact["path"]).read_text())
    if proposals["review_id"] != request.review_id:
        raise ValueError("Rule review is out of date")
    with jobs.db.connect() as conn:
        latest = conn.execute(
            """SELECT json_extract(p.payload_json,'$.value.review_id') AS review_id,
               EXISTS (SELECT 1 FROM events e WHERE e.session_id=p.session_id AND e.job_id=p.job_id
                       AND json_extract(e.payload_json,'$.name')='editing.decided'
                       AND json_extract(e.payload_json,'$.value.decision')='finish'
                       AND json_extract(e.payload_json,'$.value.revision_id')=?) AS confirmed
               FROM events p WHERE p.session_id=? AND json_extract(p.payload_json,'$.name')='rules.proposed'
               ORDER BY p.seq DESC LIMIT 1""", (job.source_revision, job.session_id),
        ).fetchone()
        already_reviewed = conn.execute(
            """SELECT 1 FROM events WHERE session_id=?
               AND json_extract(payload_json,'$.name')='rules.reviewed'
               AND json_extract(payload_json,'$.value.review_id')=?""",
            (job.session_id, request.review_id),
        ).fetchone()
        if (latest is None or latest["review_id"] != request.review_id or not latest["confirmed"]
                or already_reviewed or jobs.editing_in_progress(conn, job.session_id, job.source_revision)):
            raise ValueError("Rule review is out of date")
    decisions = {(item.rule_id, item.rule_revision): item for item in request.decisions}
    entries = {(item["rule"]["rule_id"], item["rule"]["rule_revision"]): item
               for item in proposals["entries"]}
    if set(decisions) != set(entries) or len(decisions) != len(request.decisions):
        raise ValueError("Review each rule exactly once")
    result = {
        "review_id": request.review_id, "variant_revision": job.source_revision,
        "decisions": [{**value, "decision": decisions[key].model_dump(mode="json")}
                      for key, value in entries.items()],
    }
    target = store.attempt_dir(job.id, job.attempt) / "rule-set.json"
    target.write_text(json.dumps(result, allow_nan=False))
    approved = store.seal(target, job.source_revision, "rule_set")
    return Publication((approved,), events=(
        {"type": "CUSTOM", "name": "rules.reviewed", "value": {
            "review_id": request.review_id, "artifact_id": approved.id,
            "accepted": [d.rule_id for d in request.decisions if d.status == "accept"],
        }},
    ))
