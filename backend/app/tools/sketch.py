import asyncio
import json
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps

from backend.app.agents.cad.read_sketch import interpret_sketch_reply, observe
from backend.app.domain.sketch import Sketch, SketchAnswers, Unknown, apply_answers
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.agent_run import job_audit
from backend.app.workflows.publish import Publication

CONTINUE_REQUESTS = frozenset({
    "continue", "please continue", "continue please", "proceed", "go on", "next", "what's next",
    "continuar", "continua", "continúa", "continúe", "sigue", "sigamos", "adelante",
    "qué sigue", "weiter", "bitte weiter", "fortfahren", "mach weiter",
})

NEXT_STEP = {
    "measurements": (
        "Fill in the remaining measurements in the card, or reply with the value and its reference edge.",
        "Ergänzen Sie die offenen Maße in der Karte oder antworten Sie mit Wert und Bezugskante.",
    ),
    "pending": (
        "Accept the original drawing in its review card to continue.",
        "Geben Sie die Originalzeichnung in der Prüfkarte frei, um fortzufahren.",
    ),
    "accept": (
        "The original drawing is approved. Select a dimension in the drawing and describe the change.",
        "Die Originalzeichnung ist freigegeben. Wählen Sie ein Maß in der Zeichnung und beschreiben Sie die Änderung.",
    ),
    "new": (
        "The measurements are saved. Check the latest CAD activity for the status of the original drawing.",
        "Die Maße sind gespeichert. Den Status der Originalzeichnung finden Sie in der letzten CAD-Aktivität.",
    ),
}


def sketch_next_step(state: str, locale: str) -> Publication:
    english, german = NEXT_STEP[state]
    return Publication(events=({"type": "CUSTOM", "name": "chat.reply", "value": {
        "text": german if locale == "de" else english,
    }},))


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
    with jobs.db.connect() as conn:
        prior = jobs.latest_sketch(conn, job.session_id, source["id"])
        review = jobs.original_drawing_decision(conn, job.session_id, prior, job.source_revision) if prior else "new"
    previous = None
    missing = False
    audit = job_audit(jobs, job)
    message = job.payload["message"]
    if prior:
        record = jobs.artifact(job.session_id, prior)
        payload = json.loads(store.path(record["path"]).read_text())
        previous = Sketch.model_validate(payload["sketch"])
        missing = any(isinstance(field, Unknown) for field in previous.observations)
        request = " ".join(message.strip().casefold().strip(".!?¡¿").split())
        if request in CONTINUE_REQUESTS:
            if not missing and review == "new":
                from backend.app.workflows.clarify_sketch import clarify_sketch

                if clarification := clarify_sketch(jobs, store, job, prior):
                    return clarification
            return sketch_next_step("measurements" if missing else review, locale)

    audit({"type": "CUSTOM", "name": "workflow.handoff", "value": {"role": "cad"}})
    if previous is not None and (missing or review != "new"):
        jobs.stage(job, "answer_sketch")
        interpreted = await interpret_sketch_reply(provider, previous, message, locale, audit)
        if not interpreted.reread:
            if not missing:
                return sketch_next_step(review, locale)
            try:
                updated = apply_answers(previous, interpreted.answers, partial=True)
            except ValueError:
                question = interpreted.question.strip() or (
                    "Können Sie die offenen Maße in der Karte bestätigen?"
                    if locale == "de" else "Could you confirm the measurements listed in the card?"
                )
                return Publication(events=({"type": "CUSTOM", "name": "chat.reply",
                                           "value": {"text": question, "author": "cad"}},))
            result = publish_sketch_answers(store, job, updated, payload, record["revision"])
            if interpreted.question.strip() and any(isinstance(field, Unknown) for field in updated.observations):
                return replace(result, events=(*result.events, {"type": "CUSTOM", "name": "chat.reply",
                               "value": {"text": interpreted.question.strip(), "author": "cad"}}))
            return result
    jobs.stage(job, "prepare_sketch")
    path = store.attempt_dir(job.id, job.attempt) / "oriented.png"
    width, height = await asyncio.to_thread(orient, store.path(source["path"]), path)
    jobs.stage(job, "read_sketch")
    sketch = await observe(provider, path.read_bytes(), message, locale,
                           audit, previous=previous, on_result_start=lambda: jobs.stage(job, "receive_sketch"))
    oriented = store.seal(path, source["revision"], "png")
    return sketch_publication(
        store, job, sketch, oriented.id, source["id"], (width, height),
        source["revision"], (oriented,),
    )


def sketch_publication(
    store, job, sketch, image_id, original_id, image_size, revision, artifacts=(), *, clarifies=None,
):
    path = store.attempt_dir(job.id, job.attempt) / "sketch.json"
    payload = {
        "review_id": uuid4().hex, "source_id": original_id, "image_id": image_id,
        "image_size": image_size, "sketch": sketch.model_dump(mode="json"),
        **({"clarifies": clarifies} if clarifies else {}),
    }
    path.write_text(json.dumps(payload, allow_nan=False))
    result = store.seal(path, revision, "sketch")
    unknown = [x.model_dump(mode="json") for x in sketch.observations if isinstance(x, Unknown)]
    return Publication((*artifacts, result), events=(
        {"type": "CUSTOM", "name": "sketch.ready", "value": {
            "review_id": payload["review_id"], "image_id": image_id, "source_id": original_id,
            "artifact_id": result.id, "image_size": image_size, "missing": unknown,
            **({"clarifies": clarifies} if clarifies else {}),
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
        if jobs.latest_sketch(conn, job.session_id, payload["source_id"]) != artifact["id"]:
            raise ValueError("That clarification card is out of date")
    sketch = apply_answers(Sketch.model_validate(payload["sketch"]), answer.answers)
    return publish_sketch_answers(store, job, sketch, payload, artifact["revision"])


def publish_sketch_answers(store, job, sketch, payload, revision):
    result = sketch_publication(
        store, job, sketch, payload["image_id"], payload["source_id"],
        payload["image_size"], revision,
        clarifies=payload.get("clarifies") if any(isinstance(field, Unknown) for field in sketch.observations) else None,
    )
    return Publication(result.artifacts, events=(
        {"type": "CUSTOM", "name": "sketch.answered", "value": {"review_id": payload["review_id"]}},
        *result.events,
    ))
