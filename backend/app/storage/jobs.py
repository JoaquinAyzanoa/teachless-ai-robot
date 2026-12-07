import hashlib
import json
from dataclasses import dataclass
from time import time_ns
from uuid import uuid4

from backend.app.storage.artifacts import Artifact
from backend.app.storage.db import Database
from backend.app.workflows.reviews import PendingReview, ReviewDecision, apply_human_decision


INDEPENDENT_JOBS = {"preview_step", "redraw_sheet", "prepare_step_simulation"}

class Conflict(ValueError):
    pass


def encode(value) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class Job:
    id: str
    session_id: str
    source_revision: str | None
    attempt: int
    operation: str
    payload: dict


class Jobs:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def event(conn, session_id, payload, job_id=None, attempt=None):
        if job_id is not None and "timestamp" not in payload:
            payload = {**payload, "timestamp": time_ns() // 1_000_000}
        cursor = conn.execute(
            "INSERT INTO events(session_id,job_id,attempt,payload_json) VALUES(?,?,?,?)",
            (session_id, job_id, attempt, encode(payload)),
        )
        return cursor.lastrowid

    def create_session(self, context=None, *, revision=None) -> str:
        session_id = uuid4().hex
        with self.db.transaction() as conn:
            conn.execute("INSERT INTO sessions VALUES(?,?,?)",
                         (session_id, revision, encode(context or {})))
        return session_id

    @staticmethod
    def session_row(conn, session_id):
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            raise KeyError(session_id)
        return row

    def submit(self, session_id, command_id, operation, payload, revision) -> str:
        with self.db.transaction() as conn:
            return self.enqueue(conn, session_id, command_id, operation, payload, revision)

    def enqueue(self, conn, session_id, command_id, operation, payload, revision) -> str:
        request_hash = hashlib.sha256(encode([operation, payload, revision]).encode()).hexdigest()
        session = self.session_row(conn, session_id)
        prior = conn.execute(
            "SELECT id,request_hash FROM jobs WHERE session_id=? AND command_id=?",
            (session_id, command_id),
        ).fetchone()
        if prior:
            if prior["request_hash"] != request_hash:
                raise Conflict("Command ID already exists with different input")
            return prior["id"]
        if operation == "edit_parameter":
            payload = {**payload, "artifact_id": self.latest_upload(conn, session_id)}
        if not self.source_is_current(conn, session_id, operation, revision, payload, session["active_revision"]):
            raise Conflict("Source revision is stale")
        job_id = uuid4().hex
        conn.execute(
            """INSERT INTO jobs(id,session_id,command_id,request_hash,operation,payload_json,
                                source_revision) VALUES(?,?,?,?,?,?,?)""",
            (job_id, session_id, command_id, request_hash, operation, encode(payload), revision),
        )
        self.event(conn, session_id, {"type": "CUSTOM", "name": "job.queued", "value": {
            "operation": operation, "artifact_id": payload.get("artifact_id"),
        }}, job_id)
        if operation in {"chat", "edit_parameter"} and isinstance(payload.get("message"), str) and payload["message"].strip():
            from backend.app.storage.agent_memory import remember_event

            seq = self.event(conn, session_id, {
                "type": "CUSTOM", "name": "chat.message", "value": {
                    "text": payload["message"], "artifact_id": payload.get("artifact_id"),
                },
            }, job_id)
            remember_event(conn, session, seq, role="director", kind="request",
                           subject_id=payload.get("dimension_id", "chat"), summary=payload["message"])
        return job_id

    def claim(self) -> Job | None:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            attempt = row["attempt"] + 1
            conn.execute("UPDATE jobs SET state='running',attempt=? WHERE id=?", (attempt, row["id"]))
            job = Job(row["id"], row["session_id"], row["source_revision"], attempt,
                      row["operation"], json.loads(row["payload_json"]))
            self.event(conn, job.session_id, {
                "type": "RUN_STARTED", "threadId": job.session_id, "runId": self.run_id(job),
            }, job.id, attempt)
            return job

    @staticmethod
    def run_id(job: Job) -> str:
        return f"{job.id}:{job.attempt}"

    def progress(self, job: Job, payload: dict) -> None:
        with self.db.transaction() as conn:
            row = self.job_row(conn, job.session_id, job.id)
            if (row["attempt"] == job.attempt and row["state"] == "running"
                    and not row["cancel_requested"]):
                seq = self.event(conn, job.session_id, payload, job.id, job.attempt)
                if payload.get("name") == "memory.consulted":
                    conn.execute(
                        "INSERT OR IGNORE INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
                        (f"assignment:{job.session_id}:{job.id}:{seq}", encode({
                            "kind": "assignment", "session_id": job.session_id,
                            "revision_id": job.source_revision, **payload["value"],
                        })),
                    )

    def stage(self, job: Job, stage: str) -> None:
        self.progress(job, {"type": "CUSTOM", "name": "workflow.stage", "value": {"stage": stage}})

    @staticmethod
    def job_row(conn, session_id, job_id):
        row = conn.execute("SELECT * FROM jobs WHERE session_id=? AND id=?",
                           (session_id, job_id)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return row

    def cancel(self, session_id: str, job_id: str) -> str:
        with self.db.transaction() as conn:
            row = self.job_row(conn, session_id, job_id)
            state = row["state"]
            if state == "queued":
                state = "cancelled"
            if state in ("running", "cancelled") and not row["cancel_requested"]:
                conn.execute("UPDATE jobs SET state=?,cancel_requested=1 WHERE id=?", (state, job_id))
                self.event(conn, session_id, {
                    "type": "CUSTOM", "name": "job.cancel", "value": {"state": state},
                }, job_id, row["attempt"])
            return state

    def cancelled(self, job: Job) -> bool:
        with self.db.connect() as conn:
            row = self.job_row(conn, job.session_id, job.id)
            return bool(row["cancel_requested"] or row["attempt"] != job.attempt)

    @staticmethod
    def insert_artifact(conn, session_id, artifact: Artifact):
        conn.execute(
            "INSERT INTO artifacts VALUES(?,?,?,?,?,?)",
            (artifact.id, session_id, artifact.revision, artifact.kind, artifact.digest, artifact.path),
        )

    def artifact(self, session_id, artifact_id):
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE session_id=? AND id=?",
                               (session_id, artifact_id)).fetchone()
            if row is None:
                raise KeyError(artifact_id)
            return row

    @staticmethod
    def latest_upload(conn, session_id):
        row = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='artifact.uploaded'
               ORDER BY seq DESC LIMIT 1""", (session_id,),
        ).fetchone()
        return row[0] if row else None

    @staticmethod
    def latest_sketch(conn, session_id, source_id):
        row = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
               AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (session_id, source_id),
        ).fetchone()
        return row[0] if row else None

    @staticmethod
    def pending_variant(conn, session_id, active_revision):
        return conn.execute(
            """SELECT r.* FROM events e JOIN reviews r ON r.session_id=e.session_id
               AND r.revision=json_extract(e.payload_json,'$.value.revision_id') AND r.kind='variant_drawing'
               WHERE e.session_id=? AND json_extract(e.payload_json,'$.name')='variant.ready'
               AND e.seq>COALESCE((SELECT MAX(seq) FROM events WHERE session_id=e.session_id
                                   AND json_extract(payload_json,'$.name')='artifact.uploaded'),0)
               AND COALESCE(json_extract(e.payload_json,'$.value.base_revision'),
                            json_extract(e.payload_json,'$.value.parent_revision'))=?
               AND (r.decision IS NULL OR r.decision='comment') ORDER BY e.seq DESC LIMIT 1""",
            (session_id, active_revision),
        ).fetchone()

    def source_is_current(self, conn, session_id, operation, revision, payload, active_revision):
        if operation in INDEPENDENT_JOBS:
            return True
        if operation == "edit_parameter":
            if "artifact_id" in payload and self.latest_upload(conn, session_id) != payload["artifact_id"]:
                return False
            draft = self.pending_variant(conn, session_id, active_revision)
            if draft:
                return draft["revision"] == revision
        return active_revision == revision

    @staticmethod
    def original_drawing_decision(conn, session_id, source_id, active_revision):
        row = conn.execute(
            """SELECT r.decision FROM reviews AS r JOIN events AS e
               ON e.session_id=r.session_id AND json_extract(e.payload_json,'$.value.revision_id')=r.revision
               WHERE r.session_id=? AND r.kind='original_drawing'
               AND json_extract(e.payload_json,'$.name')='drawing.ready'
               AND json_extract(e.payload_json,'$.value.source_id')=?
               AND (r.decision='accept' OR ((r.decision IS NULL OR r.decision='comment') AND r.source_revision IS ?
                    AND (json_extract(e.payload_json,'$.value.requested_in_chat')=1
                         OR NOT COALESCE(json_extract(e.payload_json,'$.value.auto_open'),0))))
               ORDER BY r.decision='accept' DESC, e.seq DESC LIMIT 1""",
            (session_id, source_id, active_revision),
        ).fetchone()
        if row is None:
            return "new"
        return "accept" if row["decision"] == "accept" else "pending"

    def decide(self, session_id, review_id, revision, decision, comment) -> str | None:
        with self.db.transaction() as conn:
            session = self.session_row(conn, session_id)
            active = session["active_revision"]
            row = conn.execute("SELECT * FROM reviews WHERE session_id=? AND id=?",
                               (session_id, review_id)).fetchone()
            if row is None:
                raise KeyError(review_id)
            if row["revision"] != revision:
                raise Conflict("Review revision is stale")
            if row["decision"] == decision and row["comment"] == comment:
                return active
            draft = self.pending_variant(conn, session_id, active) if row["kind"] == "variant_drawing" else None
            current = draft["id"] == review_id if draft else row["source_revision"] == active
            if row["decision"] in ("accept", "reject") or not current:
                raise Conflict("Review is no longer pending for the active revision")
            drawing = None
            sketch_source = None
            if row["kind"] == "original_drawing":
                event = conn.execute(
                    """SELECT json_extract(payload_json,'$.value') FROM events
                       WHERE session_id=? AND json_extract(payload_json,'$.name')='drawing.ready'
                       AND json_extract(payload_json,'$.value.revision_id')=?
                       ORDER BY seq DESC LIMIT 1""", (session_id, revision),
                ).fetchone()
                drawing = json.loads(event[0]) if event else None
                if drawing:
                    source = drawing["source_id"]
                    sketch = conn.execute(
                        """SELECT json_extract(payload_json,'$.value.source_id') FROM events
                           WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
                           AND json_extract(payload_json,'$.value.artifact_id')=?
                           ORDER BY seq DESC LIMIT 1""", (session_id, source),
                    ).fetchone()
                    if sketch:
                        sketch_source = sketch[0]
                        if (sketch_source != self.latest_upload(conn, session_id)
                                or self.latest_sketch(conn, session_id, sketch_source) != source):
                            raise Conflict("This drawing belongs to a previous sketch revision")
                    elif drawing.get("auto_open") and source != self.latest_upload(conn, session_id):
                        raise Conflict("This drawing belongs to a previous attachment")
            review = PendingReview(review_id, revision, tuple(json.loads(row["artifact_ids_json"])))
            updated = apply_human_decision(review, ReviewDecision(review_id, revision, decision), active)
            self._record_review(conn, session, row, decision, comment, updated)
            if decision == "accept" and drawing and sketch_source:
                self.enqueue(conn, session_id, f"original:{drawing['mesh_id']}", "simulate_reference",
                             {"artifact_id": drawing["mesh_id"], "source_id": sketch_source}, revision)
            return updated

    def _record_review(self, conn, session, review, decision, comment, active_revision):
        from backend.app.storage.agent_memory import remember_event

        conn.execute("UPDATE reviews SET decision=?,comment=? WHERE id=?", (decision, comment, review["id"]))
        conn.execute("UPDATE sessions SET active_revision=? WHERE id=?", (active_revision, session["id"]))
        seq = self.event(conn, session["id"], {"type": "CUSTOM", "name": "review.decided", "value": {
            "review_id": review["id"], "revision_id": review["revision"], "decision": decision, "comment": comment,
        }})
        remember_event(conn, session, seq, role="director", kind="decision", subject_id=review["id"],
                       revision=review["revision"], summary=f"Technician chose {decision} for {review['kind']} "
                                                          f"{review['revision']}. {comment or ''}")

    def decide_editing(self, session_id: str, revision: str, decision: str) -> str | None:
        with self.db.transaction() as conn:
            session = self.session_row(conn, session_id)
            active = session["active_revision"]
            draft = self.pending_variant(conn, session_id, active)
            current_revision = draft["revision"] if draft else active
            if current_revision != revision:
                raise Conflict("Only the latest variant can be confirmed")
            if not draft and not conn.execute(
                """SELECT 1 FROM reviews WHERE session_id=? AND revision=?
                   AND kind='variant_drawing' AND decision='accept'""", (session_id, revision),
            ).fetchone():
                raise Conflict("Only the latest variant can be confirmed")
            upload = conn.execute(
                """SELECT MAX(seq) FROM events WHERE session_id=?
                   AND json_extract(payload_json,'$.name')='artifact.uploaded'""", (session_id,),
            ).fetchone()[0]
            if upload is not None and not conn.execute(
                """SELECT 1 FROM events WHERE session_id=? AND seq>?
                   AND json_extract(payload_json,'$.name')='variant.ready'
                   AND json_extract(payload_json,'$.value.revision_id')=?""", (session_id, upload, revision),
            ).fetchone():
                raise Conflict("This variant belongs to a previous attachment")
            prior = conn.execute(
                """SELECT job_id,json_extract(payload_json,'$.value.decision') AS decision
                   FROM events WHERE session_id=? AND json_extract(payload_json,'$.name')='editing.decided'
                   AND json_extract(payload_json,'$.value.revision_id')=? ORDER BY seq DESC LIMIT 1""",
                (session_id, revision),
            ).fetchone()
            if prior and prior["decision"] == decision:
                return prior["job_id"]
            if prior and prior["decision"] == "finish":
                raise Conflict("Editing was already confirmed for this revision")
            if decision == "finish":
                if self.edit_job_in_progress(conn, session_id, revision):
                    raise Conflict("Wait for the current CAD change to finish")
                if draft:
                    self._record_review(conn, session, draft, "accept", draft["comment"], revision)
                job_id = self.enqueue(conn, session_id, f"rules:confirmed:{revision}", "discover_rules", {}, revision)
            else:
                job_id = None
            self.event(conn, session_id, {"type": "CUSTOM", "name": "editing.decided", "value": {
                "revision_id": revision, "decision": decision,
            }}, job_id)
            return job_id

    @staticmethod
    def edit_job_in_progress(conn, session_id: str, revision: str) -> bool:
        return conn.execute(
            """SELECT 1 FROM jobs WHERE session_id=? AND source_revision=?
               AND operation='edit_parameter' AND state IN ('queued','running') LIMIT 1""",
            (session_id, revision),
        ).fetchone() is not None

    def editing_in_progress(self, conn, session_id: str, revision: str) -> bool:
        return bool(self.pending_variant(conn, session_id, revision)) or self.edit_job_in_progress(conn, session_id, revision)

    @staticmethod
    def rules_authorized(conn, job: Job) -> bool:
        return conn.execute(
            """SELECT 1 FROM events WHERE session_id=? AND job_id=?
               AND json_extract(payload_json,'$.name')='editing.decided'
               AND json_extract(payload_json,'$.value.decision')='finish'
               AND json_extract(payload_json,'$.value.revision_id')=?""",
            (job.session_id, job.id, job.source_revision),
        ).fetchone() is not None

    def events(self, session_id, after=0, limit=100):
        with self.db.connect() as conn:
            self.session_row(conn, session_id)
            rows = conn.execute(
                """SELECT seq,job_id,attempt,payload_json FROM events
                   WHERE session_id=? AND seq>? ORDER BY seq LIMIT ?""",
                (session_id, after, limit),
            )
            return [
                {"seq": r["seq"], "job_id": r["job_id"], "attempt": r["attempt"],
                 "payload": json.loads(r["payload_json"])}
                for r in rows
            ]

    def recover(self):
        with self.db.transaction() as conn:
            rows = conn.execute("SELECT * FROM jobs WHERE state='running'").fetchall()
            for row in rows:
                state = "cancelled" if row["cancel_requested"] else "failed"
                conn.execute("UPDATE jobs SET state=?,detail='Worker stopped' WHERE id=?",
                             (state, row["id"]))
                self.event(conn, row["session_id"], {
                    "type": "RUN_ERROR", "message": "Worker stopped", "code": state,
                }, row["id"], row["attempt"])

    def retry(self, session_id, job_id) -> str:
        with self.db.transaction() as conn:
            row = self.job_row(conn, session_id, job_id)
            session = self.session_row(conn, session_id)
            if row["state"] == "queued":
                return "queued"
            if row["state"] != "failed" or not self.source_is_current(
                conn, session_id, row["operation"], row["source_revision"], json.loads(row["payload_json"]), session["active_revision"],
            ):
                raise Conflict("Only failed work on the active revision can be retried")
            conn.execute("UPDATE jobs SET state='queued',cancel_requested=0,detail=NULL WHERE id=?",
                         (job_id,))
            return "queued"
