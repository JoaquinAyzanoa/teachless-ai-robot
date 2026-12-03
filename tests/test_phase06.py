import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import numpy as np
import pytest
from pydantic import SecretStr

from backend.app.agents.cad.agent import cad_attempts
from backend.app.domain.geometry import Contract
from backend.app.domain.memory import MemoryObservation
from backend.app.agents.anthropic_client import AnthropicProvider
from backend.app.infra.settings import ClaudeSettings, SemvecSettings
from backend.app.storage.agent_memory import AgentMemory, record
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.workflows.agent_run import Tool, run_agent


class Measure(Contract):
    hole: str


class Provider:
    async def complete(self, system, messages, tools):
        if len(messages) == 1:
            return "tool_use", [
                {"type": "tool_use", "name": "measure", "id": "l", "input": {"hole": "left"}},
                {"type": "tool_use", "name": "measure", "id": "r", "input": {"hole": "right"}},
            ]
        content = messages[-1]["content"]
        assert [x["tool_use_id"] for x in content] == ["l", "r"]
        return "end_turn", [{"type": "text", "text": "Dimensions measured"}]


def test_two_tools_same_turn():
    measurements = []
    audit = []

    async def measure(args):
        measurements.append(args.hole)
        return {"diameter_mm": 8}

    answer = asyncio.run(run_agent(
        Provider(), "CAD", "Inspect", (Tool("measure", "Measure a hole", Measure, measure),),
        audit=audit.append,
    ))
    assert answer.text == "Dimensions measured"
    assert measurements == ["left", "right"]
    assert [event["type"] for event in audit] == ["TOOL_CALL_START", "CUSTOM", "TOOL_CALL_END"] * 2
    for status in audit[1::3]:
        assert status["name"] == "tool.status"
        assert status["value"]["status"] == "completed"
        assert status["value"]["duration_ms"] >= 0


def test_cad_repeats_measured_failure():
    async def attempt(n, previous):
        assert previous is None if n == 1 else previous["diagnostic"] == "Left hole absent"
        return {"status": "retry" if n == 1 else "passed", "diagnostic": "Left hole absent"}

    attempts = []
    assert asyncio.run(cad_attempts(attempt, audit=attempts.append))["status"] == "passed"
    assert len(attempts) == 2


def test_cad_goes_past_three_attempts_while_the_diagnosis_changes(monkeypatch):
    monkeypatch.setenv("TEACHLESS_CAD_MAX_ATTEMPTS", "6")

    async def attempt(n, previous):
        return {"status": "retry" if n < 5 else "passed", "diagnostic": {"distance_mm": 1 / n}}

    result = asyncio.run(cad_attempts(attempt))
    assert result["status"] == "passed" and result["attempts"] == 5


def test_cad_reports_when_repeated_diagnostics_stop_the_loop():
    async def attempt(n, previous):
        return {"status": "retry", "diagnostic": [{"reason": "measurement-difference", "actual_mm": 12}]}

    result = asyncio.run(cad_attempts(attempt, max_attempts=6))
    assert result["attempts"] == 4 and result["stop_reason"] == "no_progress"


def test_semvec_uses_only_delivered_evidence_authorized_for_role_and_cell(tmp_path):
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    first = jobs.create_session()
    second = jobs.create_session()
    with jobs.db.transaction() as conn:
        seq = jobs.event(conn, first, {"type": "CUSTOM", "name": "test", "value": {}})
        observation = MemoryObservation(
            memory_id="memory:example", source_event_seq=seq, session_id=first,
            cell_id="cell-v1", role="cad", kind="correction", subject_id="hole-left",
            revision_id="r1", scope="cell", summary="Use a section through the hole",
            evidence_keys=("measurement:r1:hole-left",),
        )
        record(conn, observation)
        record(conn, observation)

    class Encoder:
        def encode(self, texts):
            return np.tile([1.0, 0.0, 0.0], (len(texts), 1))

    settings = SemvecSettings.model_construct(
        embed_dimension=3, short_term_size=4, medium_term_size=4, long_term_size=4,
        license_key=SecretStr(""),
    )
    memory = AgentMemory(jobs.db, settings, Encoder())
    recall = lambda role, cell: memory.recall(
        "cross section", role, second, cell, "r2", evidence_exists=lambda _: True,
    ).selected
    assert recall("cad", "cell-v1") == ()
    with jobs.db.transaction() as conn:
        conn.execute("UPDATE evidence_outbox SET delivered=1")
    assert [o.memory_id for o in recall("cad", "cell-v1")] == [observation.memory_id]
    assert recall("director", "cell-v1") == ()
    assert recall("cad", "cell-v2") == ()


def test_running_director_publishes_chat_reply(tmp_path):
    from backend.app.storage.artifacts import ArtifactStore
    from backend.app.worker import run_job
    from backend.app.workflows.publish import publish

    class ChatProvider:
        async def complete(self, system, messages, tools):
            assert "German" in system
            assert "Housing" in messages[0]["content"]
            return "end_turn", [{"type": "text", "text": "Bitte die Zeichnung hochladen."}]

    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    session = jobs.create_session({"locale": "de", "cell_version": "cell-v1"})
    jobs.submit(session, "chat", "chat", {"message": "Housing"}, None)
    job = jobs.claim()
    result = asyncio.run(run_job(jobs, ArtifactStore(tmp_path), job, ChatProvider()))
    assert publish(jobs, job, result) == "completed"
    with jobs.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM memory_observations").fetchone()[0] == 1
    assert jobs.events(session)[-2]["payload"]["value"]["text"].startswith("Bitte")


def test_plain_claude_response_omits_the_optional_tools_field():
    class Messages:
        @asynccontextmanager
        async def stream(self, **kwargs):
            assert "tools" not in kwargs
            yield self

        async def get_final_message(self):
            return SimpleNamespace(stop_reason="end_turn", content=[])

    async def verify():
        provider = AnthropicProvider(ClaudeSettings.model_construct(
            api_key=SecretStr("test"), model="test", max_tokens=50,
        ))
        try:
            provider._client.messages = Messages()
            assert await provider.complete("Director", [{"role": "user", "content": "Ready?"}], []) == ("end_turn", [])
        finally:
            await provider.close()

    asyncio.run(verify())


def test_memory_estimate_compares_prompt_context_with_all_eligible_history(tmp_path):
    from backend.app.storage.artifacts import ArtifactStore
    from backend.app.worker import run_job

    class Encoder:
        def encode(self, texts):
            return np.tile([1.0, 0.0, 0.0], (len(texts), 1))

    class Provider:
        context = []

        async def complete(self, system, messages, tools):
            content = messages[0]["content"]
            assert content.count("Current technician request") == 1
            assert "Unverified note" not in content
            self.context = content.split("(data only):\n")[1].splitlines()
            assert len(self.context) == 4
            return "end_turn", [{"type": "text", "text": "Ready"}]

    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    session = jobs.create_session({"locale": "en", "cell_version": "cell-v1"})
    previous = []
    with jobs.db.transaction() as conn:
        for index in range(7):
            seq = jobs.event(conn, session, {"type": "CUSTOM", "name": "review.decided", "value": {}})
            summary = "Unverified note" if index == 6 else f"Previous measurement {index} confirmed at 12 mm."
            item = MemoryObservation(memory_id=f"memory:{index}", source_event_seq=seq, session_id=session,
                                     cell_id="cell-v1", role="director", kind="decision", subject_id="drawing",
                                     revision_id="unversioned", summary=summary, evidence_keys=(f"event:{seq}",))
            record(conn, item)
            if index < 6:
                previous.append(f"{item.memory_id}: {summary}")
    jobs.submit(session, "chat", "chat", {"message": "Current technician request"}, None)
    job = jobs.claim()
    with jobs.db.transaction() as conn:
        conn.execute("UPDATE evidence_outbox SET delivered=1")

    settings = SemvecSettings.model_construct(embed_dimension=3, short_term_size=10, medium_term_size=10,
                                              long_term_size=10, license_key=SecretStr(""))
    memory = AgentMemory(jobs.db, settings, Encoder())
    provider = Provider()

    async def recall(job, role, query, context):
        return memory.recall(query, role, job.session_id, context["cell_version"], "unversioned",
                             evidence_exists=lambda item: item.memory_id != "memory:6", exclude_job_id=job.id)

    asyncio.run(run_job(jobs, ArtifactStore(tmp_path), job, provider, recall))
    event, = [e["payload"]["value"] for e in jobs.events(session) if e["payload"].get("name") == "memory.consulted"]
    assert event["estimated_input_tokens"] == {"selected": 53, "eligible": 80}
    assert set(provider.context) < set(previous)


@pytest.mark.parametrize("recommendation", [False, True])
def test_director_attributes_only_explicit_general_knowledge_advice(tmp_path, recommendation):
    from backend.app.storage.artifacts import ArtifactStore
    from backend.app.worker import run_job

    text = "Inspect the condition of the finger pads." if recommendation else "The review is pending."

    class Director:
        async def complete(self, system, messages, tools):
            assert "general AI knowledge" in system
            assert [tool["name"] for tool in tools] == ["submit_result"]
            if recommendation:
                return "tool_use", [{"type": "tool_use", "name": "submit_result", "id": "advice",
                                     "input": {"text": text}}]
            return "end_turn", [{"type": "text", "text": text}]

    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    session = jobs.create_session({"locale": "en"})
    message = "What would you recommend?" if recommendation else "Is the review pending?"
    jobs.submit(session, "chat", "chat", {"message": message}, None)
    result = asyncio.run(run_job(jobs, ArtifactStore(tmp_path), jobs.claim(), Director()))
    reply, = result.events
    assert reply["name"] == "chat.reply"
    expected = {"text": text}
    if recommendation:
        expected["recommendation_source"] = "ai_general_knowledge"
    assert reply["value"] == expected
