import asyncio
import json

from ag_ui.core import (
    CustomEvent, RunErrorEvent, RunFinishedEvent, RunStartedEvent,
    ToolCallEndEvent, ToolCallStartEvent,
)
from ag_ui.encoder import EventEncoder
from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from backend.app.agents.reglas.recovery import recommend_grip_review, saved_batch_proposal
from backend.app.api.catalog import service_jobs

router = APIRouter(prefix="/api/v1/sessions")
TYPES = {
    "CUSTOM": CustomEvent, "RUN_STARTED": RunStartedEvent, "RUN_FINISHED": RunFinishedEvent,
    "RUN_ERROR": RunErrorEvent, "TOOL_CALL_START": ToolCallStartEvent,
    "TOOL_CALL_END": ToolCallEndEvent,
}


def public_event(row):
    payload = row["payload"]
    if payload.get("name") == "simulation.completed":
        batch = payload["value"]
        proposal = saved_batch_proposal(batch)
        if proposal != batch.get("proposal"):
            batch = {**batch, "proposal": proposal}
        if "agent_recommendation" not in batch and (recommendation := recommend_grip_review(batch)):
            batch = {**batch, "agent_recommendation": recommendation}
        payload = {**payload, "value": batch}
    return {
        **payload, "metadata": {"jobId": row["job_id"], "attempt": row["attempt"]},
    }


def frame(row):
    content = public_event(row)
    model = TYPES[content["type"]].model_validate(content)
    return f"id: {row['seq']}\n" + EventEncoder().encode(model)


@router.get("/{session_id}")
def snapshot(session_id: str):
    jobs = service_jobs()
    with jobs.db.connect() as conn:
        conn.execute("BEGIN")
        try:
            session = jobs.session_row(conn, session_id)
        except KeyError as error:
            raise HTTPException(404, "Session not found") from error
        rows = conn.execute(
            "SELECT seq,job_id,attempt,payload_json FROM events WHERE session_id=? ORDER BY seq",
            (session_id,),
        ).fetchall()
        events = [{"seq": row["seq"], "event": public_event({
            **dict(row), "payload": json.loads(row["payload_json"]),
        })} for row in rows]
        return {
            "session_id": session_id, "context": json.loads(session["context_json"]),
            "active_revision": session["active_revision"], "events": events,
            "last_seq": events[-1]["seq"] if events else 0,
        }


@router.get("/{session_id}/events")
async def events(
    session_id: str, request: Request, after: int = Query(0, ge=0),
    last_event_id: str | None = Header(None),
):
    jobs = service_jobs()
    try:
        if last_event_id is not None:
            after = int(last_event_id)
            if after < 0:
                raise ValueError
        jobs.events(session_id, after, 1)
    except ValueError as error:
        raise HTTPException(400, "Invalid SSE cursor") from error
    except KeyError as error:
        raise HTTPException(404, "Session not found") from error

    async def stream():
        cursor = after
        idle = 0
        while not await request.is_disconnected():
            batch = await asyncio.to_thread(jobs.events, session_id, cursor)
            if batch:
                for row in batch:
                    yield frame(row)
                    cursor = row["seq"]
                idle = 0
            else:
                if idle % 20 == 0:
                    yield ": keepalive\n\n"
                idle += 1
                await asyncio.sleep(.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
