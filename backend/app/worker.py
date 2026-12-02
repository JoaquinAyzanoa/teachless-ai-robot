"""Entry point for the local worker."""

import asyncio
import fcntl
import json

from backend.app.agents.anthropic_client import AnthropicProvider, ProviderUnavailable
from backend.app.agents.director.agent import reply
from backend.app.infra.settings import ClaudeSettings, SemvecSettings, ServiceSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.publish import Publication, publish


async def run_job(jobs: Jobs, store: ArtifactStore, job: Job, provider=None, memory=None) -> Publication:
    if job.operation == "validate_batch":
        from backend.app.workflows.validate_batch import validate_batch

        return await validate_batch(jobs, store, job)
    if job.operation == "correct_simulation":
        from backend.app.workflows.validate_batch import apply_correction

        return apply_correction(jobs, store, job)
    if job.operation == "simulate_reference":
        from backend.app.workflows.reference_playback import original_playback

        return await original_playback(jobs, store, job)
    if job.operation == "compile_candidate":
        from backend.app.workflows.compile_candidate import compile_candidate

        return await compile_candidate(jobs, store, job)
    if job.operation == "correct_rule":
        from backend.app.workflows.compile_candidate import correct_rule

        return correct_rule(jobs, store, job)
    if job.operation == "discover_rules":
        if provider is None:
            raise RuntimeError("Claude provider is unavailable")
        from backend.app.agents.reglas.discover import discover

        with jobs.db.connect() as conn:
            context = json.loads(jobs.session_row(conn, job.session_id)["context_json"])
        notes = await memory(job, "reglas", "History rules and examples", context) if memory else []
        if notes:
            jobs.progress(job, {"type": "CUSTOM", "name": "memory.consulted", "value": {
                "role": "reglas", "memory_ids": [item.memory_id for item in notes],
            }})
        return await discover(jobs, store, job, provider,
                              [f"{item.memory_id}: {item.summary}" for item in notes],
                              context.get("locale"))
    if job.operation == "review_rules":
        from backend.app.workflows.review_rules import review_rules

        return review_rules(jobs, store, job)
    if job.operation == "edit_parameter":
        from backend.app.workflows.edit_selection import edit

        if provider is None:
            raise RuntimeError("Claude provider is unavailable")
        return await edit(jobs, store, job, provider)
    if job.operation == "build_original":
        if provider is None:
            raise RuntimeError("Claude provider is unavailable")
        from backend.app.agents.cad.reconstruct import reconstruct

        with jobs.db.connect() as conn:
            session_context = json.loads(jobs.session_row(conn, job.session_id)["context_json"])
        source = jobs.artifact(job.session_id, job.payload["artifact_id"])
        observations = await memory(job, "cad", "Reconstruct the submitted part", session_context) if memory else []
        return await reconstruct(
            jobs, store, job, source, provider,
            context=[f"{item.memory_id}: {item.summary}" for item in observations],
        )
    if job.operation == "answer_fields":
        from backend.app.tools.sketch import complete_fields

        return complete_fields(jobs, store, job)
    if job.operation == "preview_step":
        from backend.app.tools.geometry import preview_step

        return await preview_step(jobs, store, job)
    if job.operation == "chat":
        if provider is None:
            raise RuntimeError("Claude provider is unavailable")
        with jobs.db.connect() as conn:
            session = jobs.session_row(conn, job.session_id)
        context = json.loads(session["context_json"])
        artifact_id = job.payload.get("artifact_id")
        if artifact_id:
            from backend.app.tools.sketch import analyze_photo

            artifact = jobs.artifact(job.session_id, artifact_id)
            if artifact["kind"] in {"png", "jpeg", "webp"}:
                return await analyze_photo(jobs, store, job, provider, artifact, context.get("locale"))
            if artifact["kind"] == "step" and job.source_revision is None:
                from backend.app.agents.cad.reconstruct import reconstruct

                observations = await memory(job, "cad", job.payload["message"], context) if memory else []
                return await reconstruct(
                    jobs, store, job, artifact, provider,
                    context=[f"{item.memory_id}: {item.summary}" for item in observations],
                )
        message = job.payload["message"]
        memories = await memory(job, "director", message, context) if memory else []
        if memories:
            jobs.progress(job, {"type": "CUSTOM", "name": "memory.consulted", "value": {
                "role": "director", "memory_ids": [item.memory_id for item in memories],
            }})
        answer = await reply(
            provider, message, context.get("locale"),
            context=[f"{item.memory_id}: {item.summary}" for item in memories],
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
