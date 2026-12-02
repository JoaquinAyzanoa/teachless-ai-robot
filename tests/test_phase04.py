from concurrent.futures import ThreadPoolExecutor
import asyncio
from threading import Barrier, Event

import pytest

from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Conflict, Jobs
from backend.app.worker import work
from backend.app.workflows.publish import Publication, publish


@pytest.fixture
def case(tmp_path):
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    store = ArtifactStore(tmp_path)
    session = jobs.create_session(revision="original")
    job_id = jobs.submit(session, "message-id", "edit", {"delta": 2}, "original")
    return jobs, store, session, job_id


@pytest.mark.parametrize("cancel_first", [True, False])
def test_cancel_publication_race(case, cancel_first):
    jobs, store, session, job_id = case
    job = jobs.claim()
    staging = store.attempt_dir(job.id, job.attempt) / "drawing.svg"
    staging.write_text("<svg/>")
    artifact = store.seal(staging, "candidate", "drawing")
    result = Publication((artifact,), "variant")
    barrier = Barrier(2)
    first_finished = Event()

    def cancel():
        barrier.wait(timeout=3)
        if not cancel_first:
            assert first_finished.wait(3)
        status = jobs.cancel(session, job_id)
        if cancel_first:
            first_finished.set()
        return status

    def complete():
        barrier.wait(timeout=3)
        if cancel_first:
            assert first_finished.wait(3)
        status = publish(jobs, job, result)
        if not cancel_first:
            first_finished.set()
        return status

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.submit(cancel), pool.submit(complete)
        assert a.result() == ("running" if cancel_first else "completed")
        assert b.result() == ("cancelled" if cancel_first else "completed")
    with jobs.db.connect() as conn:
        assert jobs.session_row(conn, session)["active_revision"] == "original"
        row = conn.execute("SELECT id FROM reviews").fetchone()
    if cancel_first:
        assert row is None
        with pytest.raises(KeyError):
            jobs.artifact(session, artifact.id)
    else:
        stored = jobs.artifact(session, artifact.id)
        assert store.path(stored["path"]).read_text() == "<svg/>"
        assert jobs.decide(session, row["id"], "candidate", "accept", None) == "candidate"


def test_recovery_retry_does_not_publish_orphan_and_stream_resumes(case):
    jobs, store, session, job_id = case
    assert jobs.submit(session, "message-id", "edit", {"delta": 2}, "original") == job_id
    with pytest.raises(Conflict):
        jobs.submit(session, "message-id", "edit", {"delta": 3}, "original")

    first = jobs.claim()
    before = jobs.events(session)
    stage = store.attempt_dir(first.id, first.attempt) / "partial"
    stage.write_text("artifact from abandoned attempt")
    orphan = store.seal(stage, "old", "drawing")
    jobs.recover()
    assert jobs.retry(session, job_id) == "queued"
    second = jobs.claim()
    assert second.attempt == first.attempt + 1
    assert publish(jobs, first, Publication((orphan,))) == "running"
    assert publish(jobs, second, Publication()) == "completed"
    after = jobs.events(session, before[-1]["seq"])
    assert [event["payload"]["type"] for event in after] == [
        "RUN_ERROR", "RUN_STARTED", "RUN_FINISHED",
    ]
    with pytest.raises(KeyError):
        jobs.artifact(session, orphan.id)


def test_review_rejects_stale_candidate(case):
    jobs, store, session, _ = case
    jobs.submit(session, "additional", "edit", {}, "original")
    review_ids = []
    for revision in ["r2", "r3"]:
        job = jobs.claim()
        p = store.attempt_dir(job.id, job.attempt) / "drawing"
        p.write_text(revision)
        publish(jobs, job, Publication((store.seal(p, revision, "drawing"),), "variant"))
        review_ids.append(jobs.events(session)[-2]["payload"]["value"]["review_id"])
    jobs.decide(session, review_ids[0], "r2", "accept", None)
    with pytest.raises(Conflict):
        jobs.decide(session, review_ids[1], "r3", "accept", None)


def test_worker_observes_cancellation(tmp_path):
    async def scenario():
        jobs = Jobs(Database(tmp_path / "session.sqlite"))
        session = jobs.create_session()
        job_id = jobs.submit(session, "probe", "status_probe", {"seconds": 20}, None)
        worker = asyncio.create_task(work(jobs, ArtifactStore(tmp_path)))
        try:
            while not any(e["payload"].get("name") == "job.progress" for e in jobs.events(session)):
                await asyncio.sleep(.01)
            assert jobs.cancel(session, job_id) == "running"
            while jobs.events(session)[-1]["payload"]["type"] != "RUN_ERROR":
                await asyncio.sleep(.01)
            assert jobs.events(session)[-1]["payload"]["code"] == "cancelled"
        finally:
            worker.cancel()
            with pytest.raises(asyncio.CancelledError):
                await worker

    async def bounded():
        await asyncio.wait_for(scenario(), 2)

    asyncio.run(bounded())
