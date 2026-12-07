import asyncio
import io
import json

import httpx2
import pytest
from anthropic import AsyncAnthropic
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from backend.app.agents import anthropic_client
from backend.app.api.catalog import service_jobs
from backend.app.api.events import frame
from backend.app.api.main import app
from backend.app.domain.sketch import Numeric, Sketch, Unknown
from backend.app.infra.settings import ClaudeSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Conflict
from backend.app.tools.sketch import orient, sketch_publication
from backend.app.worker import run_job
from backend.app.workflows.publish import Publication, publish


def test_exif_orientation_applies_to_uploaded_working_image(tmp_path):
    source, target = tmp_path / "source.jpg", tmp_path / "oriented.png"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (20, 10), (200, 200, 200)).save(source, exif=exif)
    assert orient(source, target) == (10, 20)
    with Image.open(target) as work:
        assert work.size == (10, 20)


def test_upload_accepts_a_jpeg_with_an_auxiliary_image(tmp_path, monkeypatch):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions",
                             json={"robot_id": "arm-a", "program_id": "load-a"}).json()["session_id"]
    photo = io.BytesIO()
    Image.new("RGB", (90, 50)).save(
        photo, "MPO", save_all=True, append_images=[Image.new("RGB", (30, 20))],
    )
    with Image.open(io.BytesIO(photo.getvalue())) as image:
        assert image.format == "MPO"

    url = f"/api/v1/sessions/{session_id}"
    upload = client.post(f"{url}/uploads", files={"file": ("drawing.jpg", photo.getvalue(), "image/jpeg")})
    assert upload.status_code == 201, upload.text
    data = upload.json()
    assert data["kind"] == "jpeg" and data["filename"] == "drawing.jpg"
    original = client.get(f"{url}/artifacts/{data['artifact_id']}")
    assert original.headers["content-type"] == "image/jpeg"
    assert original.content == photo.getvalue()

    row = service_jobs().artifact(session_id, data["artifact_id"])
    assert orient(ArtifactStore(tmp_path).path(row["path"]), tmp_path / "oriented.png") == (90, 50)


def test_photo_progress_reaches_event_feed_before_claude_finishes(tmp_path, monkeypatch):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    session = client.post("/api/v1/sessions",
                          json={"robot_id": "arm-a", "program_id": "load-a"}).json()["session_id"]
    photo = io.BytesIO()
    Image.new("RGB", (90, 50)).save(photo, "PNG")
    upload = client.post(f"/api/v1/sessions/{session}/uploads",
                         files={"file": ("drawing.png", photo.getvalue())}).json()
    jobs = service_jobs()
    assert jobs.claim() is None
    jobs.submit(session, "read", "chat", {"message": "Read drawing", "artifact_id": upload["artifact_id"]}, None)
    job = jobs.claim()
    store = ArtifactStore(tmp_path)

    def chunk(kind, **fields):
        return f"event: {kind}\ndata: {json.dumps(dict(type=kind, **fields))}\n\n".encode()

    async def verify():
        started, send_tool, tool_sent, finish = (asyncio.Event() for _ in range(4))

        class VisionStream(httpx2.AsyncByteStream):
            async def __aiter__(self):
                yield chunk("message_start", message={"id": "vision", "type": "message", "role": "assistant",
                            "model": "test", "content": [], "usage": {"input_tokens": 30, "output_tokens": 0}})
                started.set()
                await send_tool.wait()
                yield chunk("content_block_start", index=0, content_block={
                    "type": "tool_use", "id": "observations", "name": "submit_result", "input": {},
                })
                tool_sent.set()
                await finish.wait()
                yield chunk("content_block_delta", index=0, delta={"type": "input_json_delta", "partial_json": json.dumps({
                    "views": ["top"], "observations": [{"kind": "unknown", "field_id": "width", "feature_id": "part",
                        "label": "Part width", "region": {"xmin": .1, "ymin": .1, "xmax": .2, "ymax": .2}}],
                })})
                yield chunk("content_block_stop", index=0)
                yield chunk("message_delta", delta={"stop_reason": "tool_use"}, usage={"output_tokens": 30})
                yield chunk("message_stop")

        transport = httpx2.MockTransport(lambda _: httpx2.Response(200, stream=VisionStream(),
                                         headers={"Content-Type": "text/event-stream"}))
        monkeypatch.setattr(anthropic_client, "AsyncAnthropic", lambda **kwargs: AsyncAnthropic(
            **kwargs, http_client=httpx2.AsyncClient(transport=transport),
        ))
        provider = anthropic_client.AnthropicProvider(ClaudeSettings.model_construct(
            api_key=SecretStr("test"), model="test", max_tokens=500,
        ))

        def stages():
            live = [json.loads(frame(row).split("\ndata: ", 1)[1]) for row in jobs.events(session)]
            assert not any(e["type"] == "RUN_FINISHED" or e.get("name") == "sketch.ready" for e in live)
            return [e["value"]["stage"] for e in live if e.get("name") == "workflow.stage"]

        try:
            task = asyncio.create_task(run_job(jobs, store, job, provider))
            await asyncio.wait_for(started.wait(), 3)
            assert stages() == ["prepare_sketch", "read_sketch"]
            send_tool.set()
            await asyncio.wait_for(tool_sent.wait(), 3)
            assert stages() == ["prepare_sketch", "read_sketch", "receive_sketch"]
            finish.set()
            assert publish(jobs, job, await task) == "completed"
            assert jobs.events(session)[-2]["payload"]["value"]["missing"][0]["label"] == "Part width"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await provider.close()

    asyncio.run(verify())


@pytest.mark.parametrize("reply_in_chat", [False, True])
def test_sketch_groups_unknown_fields_then_uses_exact_user_measures(tmp_path, monkeypatch, reply_in_chat):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    session_id = client.post("/api/v1/sessions",
                             json={"robot_id": "arm-a", "program_id": "load-a"}).json()["session_id"]
    photo = io.BytesIO()
    Image.new("RGB", (90, 50)).save(photo, "PNG")
    upload = client.post(f"/api/v1/sessions/{session_id}/uploads",
                         files={"file": ("drawing.png", photo.getvalue())}).json()
    jobs = service_jobs()
    store = ArtifactStore(tmp_path)
    guide = {"start": {"x": .6, "y": .5}, "end": {"x": .7, "y": .5}, "line_at": {"x": .6, "y": .35}}

    class Vision:
        async def complete(self, prompt, messages, tools):
            assert messages[0]["content"][0]["source"]["media_type"] == "image/png"
            assert tools[-1]["name"] == "submit_result"
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "sketch", "input": {
                "views": ["top"],
                "observations": [
                    {"kind": "unknown", "field_id": "thickness", "feature_id": "body",
                     "label": "Wall thickness", "region": dict(xmin=.1, ymin=.1, xmax=.2, ymax=.2)},
                    {"kind": "unknown", "field_id": "left-depth", "feature_id": "left",
                     "label": "Left hole depth", "allow_through": True,
                     "dimension_guide": guide,
                     "region": dict(xmin=.5, ymin=.5, xmax=.6, ymax=.6)},
                    {"kind": "numeric", "field_id": "right-depth", "feature_id": "right",
                     "label": "Right hole depth", "value": 8, "unit": "mm",
                     "region": dict(xmin=.7, ymin=.5, xmax=.8, ymax=.6)},
                ],
            }}]

    jobs.submit(session_id, "draw", "chat", {"message": "Read drawing", "artifact_id": upload["artifact_id"]}, None)
    job = jobs.claim()
    publish(jobs, job, asyncio.run(run_job(jobs, store, job, Vision())))
    card = jobs.events(session_id)[-2]["payload"]["value"]
    assert {item["field_id"] for item in card["missing"]} == {"thickness", "left-depth"}
    hole, = [item for item in card["missing"] if item["field_id"] == "left-depth"]
    assert hole["dimension_guide"] == {**guide, "kind": "distance"}
    answers = {
        "artifact_id": card["artifact_id"], "review_id": card["review_id"],
        "answers": {"thickness": {"kind": "numeric", "value": 2, "unit": "cm"},
                    "left-depth": {"kind": "through"}},
    }
    if reply_in_chat:
        def send_reply(command_id, message, result):
            class ChatVision:
                async def complete(self, prompt, messages, tools):
                    context = messages[0]["content"]
                    assert isinstance(context, str) and message in context
                    assert "confirmed measurement" in context
                    return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "reply",
                                        "input": result}]

            jobs.submit(session_id, command_id, "chat", {"message": message, "artifact_id": upload["artifact_id"]}, None)
            job = jobs.claim()
            publication = asyncio.run(run_job(jobs, store, job, ChatVision()))
            assert publish(jobs, job, publication) == "completed"
            return publication

        unclear = send_reply("ambiguous", "It is 20 mm from that side.", {
            "question": "Which measurement does 20 mm refer to?",
        })
        assert not unclear.artifacts
        assert unclear.events[0]["value"] == {"text": "Which measurement does 20 mm refer to?", "author": "cad"}
        part = send_reply("thickness", "The wall is 2 cm.", {
            "answers": {"thickness": answers["answers"]["thickness"]}, "question": "Does the left hole go through?",
        })
        assert [f["field_id"] for f in part.events[1]["value"]["missing"]] == ["left-depth"]
        assert part.events[1]["value"]["missing"][0]["dimension_guide"] == hole["dimension_guide"]
        assert jobs.claim() is None
        output = send_reply("depth", "The left hole goes through.", {
            "answers": {"left-depth": answers["answers"]["left-depth"]},
        })
    else:
        jobs.submit(session_id, "resolve", "answer_fields", answers, None)
        job = jobs.claim()
        output = asyncio.run(run_job(jobs, store, job))
        publish(jobs, job, output)
    resolved = json.loads(store.path(output.artifacts[0].path).read_bytes())
    sketch = Sketch.model_validate(resolved["sketch"])
    assert not any(isinstance(item, Unknown) for item in sketch.observations)
    assert [item.value_mm for item in sketch.observations if isinstance(item, Numeric)] == [20, 8]
    assert sketch.observations[1].kind == "through"
    assert jobs.claim().operation == "build_original"
    jobs.submit(session_id, "old-card", "answer_fields", answers, None)
    with pytest.raises(ValueError, match="out of date"):
        asyncio.run(run_job(jobs, store, jobs.claim()))

    class CorrectionVision:
        async def complete(self, prompt, messages, tools):
            context = messages[0]["content"][1]["text"]
            assert "Read the revised measurements" in context
            assert "Prior observations to revise" in context
            assert '"value":2.0,"unit":"cm","source":"technician"' in context
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "revised",
                                "input": sketch.model_dump(mode="json")}]

    jobs.submit(session_id, "correction", "chat",
                {"message": "Read the revised measurements", "artifact_id": upload["artifact_id"]}, None)
    next_sketch = asyncio.run(run_job(jobs, store, jobs.claim(), CorrectionVision()))
    assert next_sketch.events[0]["value"]["missing"] == []


def test_only_the_drawing_from_the_latest_sketch_can_be_approved(tmp_path, monkeypatch):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    session = jobs.create_session()
    with jobs.db.transaction() as conn:
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded",
                                   "value": {"artifact_id": "photo"}})
        for revision in ("first", "corrected"):
            sketch = f"sketch-{revision}"
            jobs.event(conn, session, {"type": "CUSTOM", "name": "sketch.ready",
                                       "value": {"source_id": "photo", "artifact_id": sketch}})
            jobs.event(conn, session, {"type": "CUSTOM", "name": "drawing.ready",
                                       "value": {"source_id": sketch, "revision_id": revision, "mesh_id": f"mesh-{revision}"}})
            conn.execute(
                "INSERT INTO reviews(id,session_id,revision,kind,artifact_ids_json) VALUES(?,?,?,?,?)",
                (f"review-{revision}", session, revision, "original_drawing", json.dumps([f"mesh-{revision}"])),
            )
    with pytest.raises(Conflict, match="previous sketch revision"):
        jobs.decide(session, "review-first", "first", "accept", None)
    assert jobs.decide(session, "review-corrected", "corrected", "accept", None) == "corrected"
    assert jobs.claim().payload == {"artifact_id": "mesh-corrected", "source_id": "photo"}


@pytest.mark.parametrize("reply_in_chat", [False, True])
def test_director_asks_about_stalled_sketch_then_cad_resumes(tmp_path, monkeypatch, reply_in_chat):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    store = ArtifactStore(tmp_path)
    session = jobs.create_session({"locale": "en"})
    image = tmp_path / "photo.png"
    Image.new("RGB", (40, 20)).save(image)
    photo = store.seal(image, "source", "png")
    region = {"xmin": .2, "xmax": .4, "ymin": .2, "ymax": .4}
    label = "Pocket offset from the bottom edge"
    sketch = Sketch.model_validate({"views": ["top"], "observations": [
        {"kind": "numeric", "field_id": "offset", "feature_id": "pocket", "label": label,
         "value": 20, "unit": "mm", "source": "technician", "region": region},
        {"kind": "numeric", "field_id": "width", "feature_id": "plate", "label": "Overall plate width",
         "value": 40, "unit": "mm", "region": region},
    ]})
    with jobs.db.transaction() as conn:
        jobs.insert_artifact(conn, session, photo)
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded", "value": {"artifact_id": photo.id}})
    jobs.submit(session, "read", "chat", {"message": "Read the sketch", "artifact_id": photo.id}, None)
    read = jobs.claim()
    observation = sketch_publication(store, read, sketch, photo.id, photo.id, (40, 20), photo.revision)
    assert publish(jobs, read, observation) == "completed"
    source_id = observation.artifacts[0].id
    build = jobs.claim()
    assert build.operation == "build_original"
    blocked = {"type": "CUSTOM", "name": "cad.reconstructed", "value": {
        "revision_id": "draft", "source_id": source_id, "passed": False, "stop_reason": "no_progress",
        "comparison": {"discrepancies": [{"field_id": "offset", "field_label": label,
                                        "reason": "measurement-difference", "expected_mm": 20, "actual_mm": 8}]},
    }}
    assert publish(jobs, build, Publication(events=(blocked,))) == "completed"
    director = jobs.claim()
    assert director is not None and director.operation == "clarify_sketch"
    follow_up = asyncio.run(run_job(jobs, store, director))
    assert publish(jobs, director, follow_up) == "completed"
    question, card = follow_up.events
    assert question["name"] == "chat.reply" and question["value"]["author"] == "director"
    assert all(text in question["value"]["text"] for text in (label, "20 mm", "8 mm", "?"))
    assert card["name"] == "sketch.ready"
    assert card["value"]["clarifies"] == source_id
    assert card["value"]["missing"][0]["region"] == region
    assert jobs.claim() is None

    answer = {"offset": {"kind": "numeric", "value": 8, "unit": "mm"}}
    if reply_in_chat:
        class TextOnly:
            async def complete(self, prompt, messages, tools):
                assert "8 mm from the bottom edge" in messages[0]["content"]
                return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "reply",
                                     "input": {"answers": answer}}]

        jobs.submit(session, "correct", "chat", {"message": "8 mm from the bottom edge", "artifact_id": photo.id}, None)
        response = jobs.claim()
        resumed = asyncio.run(run_job(jobs, store, response, TextOnly()))
    else:
        jobs.submit(session, "correct", "answer_fields", {
            "artifact_id": card["value"]["artifact_id"], "review_id": card["value"]["review_id"], "answers": answer,
        }, None)
        response = jobs.claim()
        resumed = asyncio.run(run_job(jobs, store, response))
    assert publish(jobs, response, resumed) == "completed"
    revised = Sketch.model_validate(json.loads(store.path(resumed.artifacts[0].path).read_text())["sketch"])
    assert [item.value_mm for item in revised.observations] == [8, 40]
    assert jobs.claim().operation == "build_original"


def test_continue_after_correcting_a_sketch_keeps_its_review_and_then_guides_editing(tmp_path, monkeypatch):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    store = ArtifactStore(tmp_path)
    session = jobs.create_session({"locale": "en"})
    image = tmp_path / "photo.png"
    Image.new("RGB", (40, 20)).save(image)
    photo = store.seal(image, "source", "png")
    with jobs.db.transaction() as conn:
        jobs.insert_artifact(conn, session, photo)
        jobs.event(conn, session, {"type": "CUSTOM", "name": "artifact.uploaded", "value": {"artifact_id": photo.id}})
    jobs.submit(session, "corrected-measurement", "answer_fields", {}, None)
    record = jobs.claim()
    sketch = Sketch.model_validate({"views": ["top"], "observations": [{
        "kind": "numeric", "field_id": "width", "feature_id": "body", "label": "Part width",
        "value": 40, "unit": "mm", "source": "technician", "region": {"xmin": 0, "xmax": .2, "ymin": 0, "ymax": .2},
    }]})
    corrected = sketch_publication(store, record, sketch, photo.id, photo.id, (40, 20), "source")
    assert publish(jobs, record, corrected) == "completed"
    build = jobs.claim()
    assert build.operation == "build_original"
    drawing_path = store.attempt_dir(build.id, build.attempt) / "drawing.svg"
    drawing_path.write_text("<svg/>")
    drawing = store.seal(drawing_path, "verified-r1", "drawing")
    assert publish(jobs, build, Publication((drawing,), "original_drawing", events=(
        {"type": "CUSTOM", "name": "drawing.ready", "value": {
            "source_id": corrected.artifacts[0].id, "revision_id": "verified-r1", "mesh_id": "reviewed-mesh",
        }},
    ))) == "completed"
    review = jobs.events(session)[-2]["payload"]["value"]

    class UnneededVision:
        async def complete(self, *_):
            pytest.fail("Continue should reuse the drawing review without reading the photo")

    def send(command_id, revision, message, provider=None):
        jobs.submit(session, command_id, "chat", {"message": message, "artifact_id": photo.id}, revision)
        job = jobs.claim()
        reply = asyncio.run(run_job(jobs, store, job, provider or UnneededVision()))
        assert publish(jobs, job, reply) == "completed"
        event, = reply.events
        assert event["name"] == "chat.reply"
        return event["value"]["text"]

    assert "Accept the original drawing" in send("continue-before-review", None, "Please continue.")
    assert jobs.decide(session, review["review_id"], "verified-r1", "accept", None) == "verified-r1"
    simulation = jobs.claim()
    assert simulation.operation == "simulate_reference"
    assert publish(jobs, simulation, Publication()) == "completed"
    assert "Select a dimension" in send("continue-after-review", "verified-r1", "Continúa")

    class TextReply:
        async def complete(self, prompt, messages, tools):
            assert isinstance(messages[0]["content"], str)
            assert "Can we move on to the next part?" in messages[0]["content"]
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "next-step",
                                 "input": {"answers": {}, "reread": False, "question": ""}}]

    assert "Select a dimension" in send(
        "ask-next-step", "verified-r1", "Can we move on to the next part?", TextReply(),
    )
    assert jobs.claim() is None
    assert sum(e["payload"].get("name") == "sketch.ready" for e in jobs.events(session)) == 1

    class CorrectOriginal:
        async def complete(self, prompt, messages, tools):
            content = messages[0]["content"]
            if isinstance(content, str):
                result = {"reread": True, "answers": {}, "question": ""}
            else:
                assert content[0]["type"] == "image"
                result = sketch.model_dump(mode="json")
                result["observations"][0]["value"] = 42
            return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "correction", "input": result}]

    jobs.submit(session, "correct-accepted-original", "chat", {
        "message": "Correct the original width to 42 mm.", "artifact_id": photo.id,
    }, "verified-r1")
    correction = jobs.claim()
    result = asyncio.run(run_job(jobs, store, correction, CorrectOriginal()))
    assert publish(jobs, correction, result) == "completed"
    assert jobs.claim().operation == "build_original"
