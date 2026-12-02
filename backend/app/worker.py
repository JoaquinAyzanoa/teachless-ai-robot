"""Entry point for the local worker."""

import asyncio
import fcntl
import json
import logging

from backend.app.agents.anthropic_client import AnthropicProvider, ProviderUnavailable
from backend.app.agents.director.agent import finish_specialist, reply
from backend.app.domain.memory import estimate_memory_tokens, memory_lines
from backend.app.infra.settings import ClaudeSettings, SemvecSettings, ServiceSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.publish import Publication, publish

logger = logging.getLogger(__name__)


def step_drawing_decision(conn, session_id, source_id, active_revision):
    row = conn.execute(
        """SELECT r.decision FROM reviews AS r JOIN events AS e
           ON e.session_id=r.session_id AND json_extract(e.payload_json,'$.value.revision_id')=r.revision
           WHERE r.session_id=? AND r.kind='original_drawing'
           AND json_extract(e.payload_json,'$.name')='drawing.ready'
           AND json_extract(e.payload_json,'$.value.source_id')=?
           AND (r.decision='accept' OR (r.decision IS NULL AND r.source_revision IS ?
                AND (json_extract(e.payload_json,'$.value.requested_in_chat')=1
                     OR NOT COALESCE(json_extract(e.payload_json,'$.value.auto_open'),0))))
           ORDER BY r.decision='accept' DESC, e.seq DESC LIMIT 1""",
        (session_id, source_id, active_revision),
    ).fetchone()
    return "new" if row is None else row["decision"] or "pending"


async def reconstruct_original(jobs, store, job, artifact, provider, load_context, revision):
    from backend.app.agents.cad.reconstruct import reconstruct

    return await finish_specialist(
        "cad", job, revision,
        lambda: reconstruct(jobs, store, job, artifact, provider, load_context=load_context),
    )


async def run_job(jobs: Jobs, store: ArtifactStore, job: Job, provider=None, memory=None) -> Publication:
    if job.operation == "prepare_release":
        from backend.app.workflows.release import prepare_release

        return await prepare_release(jobs, store, job)
    if job.operation == "validate_batch":
        from backend.app.workflows.validate_batch import validate_batch

        return await validate_batch(jobs, store, job)
    if job.operation == "correct_simulation":
        from backend.app.workflows.validate_batch import apply_correction

        return apply_correction(jobs, store, job)
    if job.operation == "prepare_step_simulation":
        from backend.app.workflows.reference_playback import prepare_step_simulation

        return await prepare_step_simulation(jobs, store, job)
    if job.operation == "simulate_reference":
        from backend.app.workflows.reference_playback import original_playback

        if source_id := job.payload.get("source_id"):
            with jobs.db.connect() as conn:
                command_id = jobs.job_row(conn, job.session_id, job.id)["command_id"]
            if command_id == f"original:{job.payload['artifact_id']}" and jobs.artifact(job.session_id, source_id)["kind"] == "step":
                return Publication()
        return await original_playback(jobs, store, job)
    if job.operation == "compile_candidate":
        from backend.app.workflows.compile_candidate import compile_candidate

        return await compile_candidate(jobs, store, job)
    if job.operation == "correct_rule":
        from backend.app.workflows.compile_candidate import correct_rule

        return correct_rule(jobs, store, job)
    if job.operation == "review_rules":
        from backend.app.workflows.review_rules import review_rules

        return review_rules(jobs, store, job)
    if job.operation == "answer_fields":
        from backend.app.tools.sketch import complete_fields

        return complete_fields(jobs, store, job)
    if job.operation == "redraw_sheet":
        from backend.app.tools.drawing import redraw_sheet

        return await redraw_sheet(jobs, store, job)
    if job.operation == "preview_step":
        from backend.app.tools.geometry import preview_step

        return await preview_step(jobs, store, job)
    if job.operation == "build_step_original":
        # Previous releases queued a reconstruction at upload time.
        return Publication()
    if job.operation in {"discover_rules", "edit_parameter", "build_original", "chat"}:
        with jobs.db.connect() as conn:
            session = jobs.session_row(conn, job.session_id)
            if session["active_revision"] != job.source_revision:
                return Publication()
            if job.operation == "discover_rules" and not jobs.rules_authorized(conn, job):
                return Publication(detail="Waiting for the technician to finish editing")
            if (job.operation == "chat" and job.payload.get("artifact_id")
                    and jobs.latest_upload(conn, job.session_id) != job.payload["artifact_id"]):
                return Publication()
        if provider is None:
            raise RuntimeError("Claude provider is unavailable")
        context = json.loads(session["context_json"])
        locale = context.get("locale")
        revision = session["active_revision"]
        message = job.payload.get("message", "Inspect the current geometry")

        async def notes(role, query):
            if memory is None:
                return []
            recall = await memory(job, role, query, context)
            lines = memory_lines(recall.selected)
            if lines:
                jobs.progress(job, {"type": "CUSTOM", "name": "memory.consulted", "value": {
                    "role": role, "memory_ids": [item.memory_id for item in recall.selected],
                    "estimated_input_tokens": {
                        "selected": estimate_memory_tokens(lines),
                        "eligible": estimate_memory_tokens(memory_lines(recall.eligible)),
                    },
                }})
            return lines

        async def cad_context():
            return await notes("cad", message)

        def handoff(role):
            jobs.progress(job, {"type": "CUSTOM", "name": "workflow.handoff", "value": {"role": role}})

        if job.operation == "discover_rules":
            from backend.app.agents.reglas.discover import discover

            handoff("reglas")
            prior = await notes("reglas", "History rules and counterexamples")
            return await finish_specialist(
                "reglas", job, revision, lambda: discover(jobs, store, job, provider, prior, locale),
            )
        if job.operation == "edit_parameter":
            from backend.app.workflows.edit_selection import edit

            handoff("cad")
            return await finish_specialist(
                "cad", job, revision, lambda: edit(jobs, store, job, provider, load_context=cad_context),
            )
        artifact_id = job.payload.get("artifact_id")
        if artifact_id:
            artifact = jobs.artifact(job.session_id, artifact_id)
            if job.operation == "build_original":
                handoff("cad")
                return await reconstruct_original(jobs, store, job, artifact, provider, cad_context, revision)
            if artifact["kind"] == "step":
                with jobs.db.connect() as conn:
                    decision = step_drawing_decision(conn, job.session_id, artifact_id, revision)
                if decision == "pending":
                    message = ("Prüfen Sie die Originalzeichnung, bevor Sie eine Änderung vornehmen."
                               if locale == "de" else "Review the original drawing before making a change.")
                    return Publication(events=(
                        {"type": "CUSTOM", "name": "chat.reply", "value": {"text": message}},
                    ))
                if decision == "new":
                    jobs.progress(job, {"type": "CUSTOM", "name": "cad.stage", "value": {"stage": "assigned"}})
                    return await reconstruct_original(
                        jobs, store, job, artifact, provider, cad_context, revision,
                    )
            if artifact["kind"] in {"png", "jpeg", "webp"}:
                from backend.app.tools.sketch import analyze_photo

                handoff("cad")
                return await finish_specialist(
                    "cad", job, revision, lambda: analyze_photo(jobs, store, job, provider, artifact, locale),
                )
        director_notes = await notes("director", message)
        jobs.stage(job, "director_reply")
        answer = await reply(
            provider, message, locale, context=director_notes,
            audit=lambda event: jobs.progress(job, event),
        )
        return Publication(detail=answer.text, events=(
            {"type": "CUSTOM", "name": "chat.reply", "value": {"text": answer.text}},
        ))
    if job.operation != "status_probe":
        raise ValueError(f"Unknown operation: {job.operation}")
    jobs.progress(job, {"type": "CUSTOM", "name": "job.progress",
                        "value": {"message": "Checking worker status"}})
    await asyncio.sleep(min(max(float(job.payload.get("seconds", 0)), 0), 30))
    return Publication(detail="Worker available")


async def work(jobs: Jobs, store: ArtifactStore, provider=None, memory=None) -> None:
    jobs.recover()
    heartbeat = store.root / "worker-heartbeat"
    while True:
        heartbeat.touch()
        job = jobs.claim()
        if job is None:
            await asyncio.sleep(.2)
            continue
        task = asyncio.create_task(run_job(jobs, store, job, provider, memory))
        try:
            while not task.done():
                await asyncio.wait((task,), timeout=.2)
                if jobs.cancelled(job):
                    task.cancel()
                    break
            result = await task
            publish(jobs, job, result)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                task.cancel()
                raise
            publish(jobs, job, None)
        except (ValueError, KeyError, ProviderUnavailable) as error:
            publish(jobs, job, None, error=str(error))
        except Exception:
            logger.exception("Unexpected failure in %s (job %s)", job.operation, job.id)
            publish(jobs, job, None, error="The worker could not complete this operation")


def main() -> None:
    service = ServiceSettings()
    claude = ClaudeSettings()
    semvec = SemvecSettings()
    service.data_dir.mkdir(parents=True, exist_ok=True)
    with (service.data_dir / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jobs = Jobs(Database(service.data_dir / "session.sqlite"))
        async def run() -> None:
            from backend.app.storage.agent_memory import live_recall

            from backend.app.storage.graph import Graph
            from backend.app.storage.project_evidence import project_loop

            provider = AnthropicProvider(claude)
            graph = Graph(service.bolt_uri)
            projection = asyncio.create_task(project_loop(jobs.db, graph))
            try:
                await work(
                    jobs, ArtifactStore(service.data_dir), provider,
                    live_recall(jobs.db, semvec, service.bolt_uri),
                )
            finally:
                projection.cancel()
                await asyncio.gather(projection, return_exceptions=True)
                graph.close()
                await provider.close()

        asyncio.run(run())


if __name__ == "__main__":
    main()
