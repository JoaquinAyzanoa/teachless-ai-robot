from dataclasses import dataclass
from uuid import uuid4

from backend.app.storage.artifacts import Artifact
from backend.app.storage.jobs import Job, Jobs, encode


@dataclass(frozen=True)
class Publication:
    artifacts: tuple[Artifact, ...] = ()
    review_kind: str | None = None
    detail: str = ""
    evidence: tuple[tuple[str, dict], ...] = ()
    events: tuple[dict, ...] = ()


def publish(jobs: Jobs, job: Job, result: Publication | None, *, error="") -> str:
    with jobs.db.transaction() as conn:
        row = jobs.job_row(conn, job.session_id, job.id)
        session = jobs.session_row(conn, job.session_id)
        if row["state"] != "running" or row["attempt"] != job.attempt:
            return row["state"]
        if row["cancel_requested"]:
            state = "cancelled"
        elif job.operation != "preview_step" and session["active_revision"] != job.source_revision:
            state = "superseded"
        elif result is None:
            state = "failed"
        else:
            state = "completed"
            for event in result.events:
                jobs.event(conn, job.session_id, event, job.id, job.attempt)
            for artifact in result.artifacts:
                jobs.insert_artifact(conn, job.session_id, artifact)
            for key, payload in result.evidence:
                conn.execute(
                    "INSERT INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
                    (key, encode(payload)),
                )
            if result.review_kind:
                revisions = {a.revision for a in result.artifacts}
                if len(revisions) != 1:
                    raise ValueError("A review requires artifacts from exactly one revision")
                review_id = uuid4().hex
                revision = revisions.pop()
                ids = [artifact.id for artifact in result.artifacts]
                conn.execute(
                    """INSERT INTO reviews(id,session_id,revision,source_revision,kind,artifact_ids_json)
                       VALUES(?,?,?,?,?,?)""",
                    (review_id, job.session_id, revision, job.source_revision,
                     result.review_kind, encode(ids)),
                )
                jobs.event(conn, job.session_id, {"type": "CUSTOM", "name": "review.requested", "value": {
                    "review_id": review_id, "revision_id": revision,
                    "kind": result.review_kind, "artifact_ids": ids,
                }}, job.id, job.attempt)
        detail = error or (result.detail if result else "")
        conn.execute("UPDATE jobs SET state=?,detail=? WHERE id=?",
                     (state, detail, job.id))
        payload = (
            {"type": "RUN_FINISHED", "threadId": job.session_id, "runId": jobs.run_id(job)}
            if state == "completed"
            else {"type": "RUN_ERROR", "code": state, "message": detail or state}
        )
        jobs.event(conn, job.session_id, payload, job.id, job.attempt)
        return state
