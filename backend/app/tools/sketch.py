import asyncio
import json
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from backend.app.agents.cad.read_sketch import observe
from backend.app.domain.sketch import Sketch, SketchAnswers, Unknown, apply_answers
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.agent_run import job_audit
from backend.app.workflows.publish import Publication


def orient(original: Path, target: Path) -> tuple[int, int]:
    with Image.open(original) as image:
        oriented = ImageOps.exif_transpose(image)
        oriented.thumbnail((1600, 1600))
        oriented = oriented.convert("RGB")
        oriented.save(target, "PNG")
        return oriented.size


async def analyze_photo(
    jobs: Jobs, store: ArtifactStore, job: Job, provider, source, locale: str,
) -> Publication:
    jobs.stage(job, "read_sketch")
    path = store.attempt_dir(job.id, job.attempt) / "oriented.png"
    width, height = await asyncio.to_thread(orient, store.path(source["path"]), path)
    with jobs.db.connect() as conn:
        prior = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
               AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (job.session_id, source["id"]),
        ).fetchone()
    previous = None
    if prior:
        record = jobs.artifact(job.session_id, prior[0])
        previous = Sketch.model_validate(json.loads(store.path(record["path"]).read_text())["sketch"])
    sketch = await observe(provider, path.read_bytes(), job.payload["message"], locale,
                           job_audit(jobs, job), previous=previous)
    oriented = store.seal(path, source["revision"], "png")
    return sketch_publication(
        store, job, sketch, oriented.id, source["id"], (width, height),
        source["revision"], (oriented,),
    )


def sketch_publication(
    store, job, sketch, image_id, original_id, image_size, revision, artifacts=(),
):
    path = store.attempt_dir(job.id, job.attempt) / "sketch.json"
    payload = {
        "review_id": uuid4().hex, "source_id": original_id, "image_id": image_id,
        "image_size": image_size, "sketch": sketch.model_dump(mode="json"),
    }
    path.write_text(json.dumps(payload, allow_nan=False))
    result = store.seal(path, revision, "sketch")
    unknown = [x.model_dump(mode="json") for x in sketch.observations if isinstance(x, Unknown)]
    return Publication((*artifacts, result), events=(
        {"type": "CUSTOM", "name": "sketch.ready", "value": {
            "review_id": payload["review_id"], "image_id": image_id, "source_id": original_id,
            "artifact_id": result.id, "image_size": image_size, "missing": unknown,
        }},
    ))


def complete_fields(jobs: Jobs, store: ArtifactStore, job: Job) -> Publication:
    answer = SketchAnswers.model_validate(job.payload)
    artifact = jobs.artifact(job.session_id, answer.artifact_id)
    if artifact["kind"] != "sketch":
        raise ValueError("Expected the sketch observation artifact")
    payload = json.loads(store.path(artifact["path"]).read_text())
    if payload["review_id"] != answer.review_id:
        raise ValueError("That clarification card is out of date")
    with jobs.db.connect() as conn:
        latest = conn.execute(
            """SELECT json_extract(payload_json,'$.value.review_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
                 AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (job.session_id, payload["source_id"]),
        ).fetchone()
        if latest is None or latest[0] != answer.review_id:
            raise ValueError("That clarification card is out of date")
    sketch = apply_answers(Sketch.model_validate(payload["sketch"]), answer.answers)
    result = sketch_publication(
        store, job, sketch, payload["image_id"], payload["source_id"],
        payload["image_size"], artifact["revision"],
    )
    return Publication(result.artifacts, events=(
        {"type": "CUSTOM", "name": "sketch.answered", "value": {"review_id": answer.review_id}},
        *result.events,
    ))
