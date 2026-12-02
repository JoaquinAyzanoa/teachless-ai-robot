"""Entry point for the local worker."""

import asyncio
import fcntl

from backend.app.infra.settings import ClaudeSettings, SemvecSettings, ServiceSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.publish import Publication, publish


async def run_job(jobs: Jobs, store: ArtifactStore, job: Job) -> Publication:
    if job.operation != "status_probe":
        raise ValueError(f"Unknown operation: {job.operation}")
    jobs.progress(job, {"type": "CUSTOM", "name": "job.progress",
                        "value": {"message": "Checking worker status"}})
    await asyncio.sleep(min(max(float(job.payload.get("seconds", 0)), 0), 30))
    return Publication(detail="Worker available")


async def work(jobs: Jobs, store: ArtifactStore) -> None:
    jobs.recover()
    heartbeat = store.root / "worker-heartbeat"
    while True:
        heartbeat.touch()
        job = jobs.claim()
        if job is None:
            await asyncio.sleep(.2)
            continue
        task = asyncio.create_task(run_job(jobs, store, job))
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
        except Exception as error:
            publish(jobs, job, None, error=str(error))


def main() -> None:
    service = ServiceSettings()
    ClaudeSettings()
    SemvecSettings()
    service.data_dir.mkdir(parents=True, exist_ok=True)
    with (service.data_dir / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        jobs = Jobs(Database(service.data_dir / "session.sqlite"))
        asyncio.run(work(jobs, ArtifactStore(service.data_dir)))


if __name__ == "__main__":
    main()
