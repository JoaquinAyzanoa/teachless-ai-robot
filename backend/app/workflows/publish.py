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
        elif not jobs.source_is_current(conn, job.session_id, job.operation, job.source_revision,
                                        job.payload, session["active_revision"]):
            state = "superseded"
        elif (job.operation in {"chat", "prepare_step_simulation"} and job.payload.get("artifact_id")
              and jobs.latest_upload(conn, job.session_id) != job.payload["artifact_id"]):
            state = "superseded"
        elif job.operation == "clarify_sketch" and jobs.latest_sketch(
            conn, job.session_id, jobs.latest_upload(conn, job.session_id),
        ) != job.payload["artifact_id"]:
            state = "superseded"
        elif result is None:
            state = "failed"
        else:
            state = "completed"
            for artifact in result.artifacts:
                jobs.insert_artifact(conn, job.session_id, artifact)
            for event in result.events:
                if event.get("name") == "variant.ready":
                    event = {**event, "value": {**event["value"], "base_revision": session["active_revision"]}}
                seq = jobs.event(conn, job.session_id, event, job.id, job.attempt)
                if event.get("name") == "rules.training_evaluated":
                    from backend.app.storage.agent_memory import remember_event

                    value = event["value"]
                    reference = "; ".join(
                        f'{row["program_id"]} ({row["error_mm"]:.2f} mm error)'
                        for row in value["train"]
                    )
                    remember_event(conn, session, seq, role="reglas", kind="evaluation",
                                   subject_id=value["rule_id"],
                                   summary=f'{value["target"]}: {value["explanation"]}. {reference}')
                if event.get("name") in {"cad.reconstructed", "variant.ready"}:
                    from backend.app.storage.agent_memory import remember_event

                    value = event["value"]
                    revision = value["revision_id"]
                    if "comparison" in value:
                        changes = value["comparison"]["discrepancies"]
                        summary = f"CAD measured revision {revision}: {changes or 'geometry verified'}"
                    else:
                        summary = f'{value["label"]}: {value["before_mm"]} → {value["after_mm"]} mm.'
                    remember_event(conn, session, seq, role="cad", kind="measurement",
                                   subject_id=value["source_id"], summary=summary, revision=revision)
                    if event["name"] == "cad.reconstructed" and value.get("passed") is False:
                        sketch_id = jobs.latest_sketch(conn, job.session_id, jobs.latest_upload(conn, job.session_id))
                        if sketch_id and sketch_id == value["source_id"]:
                            jobs.enqueue(conn, job.session_id, f"clarify:{sketch_id}", "clarify_sketch",
                                         {"artifact_id": sketch_id}, job.source_revision)
                if event.get("name") == "release.ready":
                    value = event["value"]
                    conn.execute(
                        """INSERT INTO releases (
                           id,session_id,candidate_revision,geometry_revision,batch_artifact_id,
                           replay_artifact_id,program_artifact_id,digest) VALUES(?,?,?,?,?,?,?,?)""",
                        (value["review_id"], job.session_id, value["candidate_revision"],
                         value["geometry_revision"], value["batch_artifact_id"],
                         value["replay_artifact_id"], value["program_artifact_id"], value["program_digest"]),
                    )
                if event.get("name") == "simulation.completed":
                    from backend.app.agents.reglas.recovery import grip_adjustment_command_id
                    from backend.app.workflows.release import all_scenarios_passed

                    value = event["value"]
                    if all_scenarios_passed(value["scenario_ids"], value["results"]):
                        jobs.enqueue(conn, job.session_id, f"release:{value['artifact_id']}", "prepare_release",
                                     {"artifact_id": value["artifact_id"]}, job.source_revision)
                    elif value.get("agent_recommendation"):
                        artifact_id = value["artifact_id"]
                        jobs.enqueue(conn, job.session_id, grip_adjustment_command_id(artifact_id),
                                     "propose_grip_adjustment", {"artifact_id": artifact_id}, job.source_revision)
                if event.get("name") == "candidate.ready":
                    value = event["value"]
                    jobs.enqueue(conn, job.session_id, f"simulate:{value['artifact_id']}", "validate_batch",
                                 {"artifact_id": value["artifact_id"], **value.get("validation_basis", {})},
                                 job.source_revision)
                if event.get("name") in {"rules.reviewed", "rules.corrected"}:
                    artifact_id = event["value"]["artifact_id"]
                    jobs.enqueue(conn, job.session_id, f"compile:{artifact_id}", "compile_candidate",
                                 {"artifact_id": artifact_id}, job.source_revision)
                if event.get("name") == "sketch.ready" and not event["value"]["missing"]:
                    artifact_id = event["value"]["artifact_id"]
                    jobs.enqueue(conn, job.session_id, f"build:{artifact_id}", "build_original",
                                 {"artifact_id": artifact_id}, job.source_revision)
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
                source_id = next((event["value"]["source_id"] for event in result.events
                                  if event.get("name") == "drawing.ready"), None)
                jobs.event(conn, job.session_id, {"type": "CUSTOM", "name": "review.requested", "value": {
                    "review_id": review_id, "revision_id": revision,
                    "kind": result.review_kind, "artifact_ids": ids,
                    **({"source_id": source_id} if job.operation == "chat" and result.review_kind == "original_drawing" and source_id else {}),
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
