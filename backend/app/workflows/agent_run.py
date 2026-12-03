import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic_ns
from typing import Protocol

from pydantic import BaseModel, ValidationError

from backend.app.storage.jobs import Job, Jobs


class Provider(Protocol):
    async def complete(self, system: str, messages: list[dict], tools: list[dict]): ...


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    function: Callable[[BaseModel], Awaitable[dict]]

    def specification(self) -> dict:
        return {
            "name": self.name, "description": self.description,
            "input_schema": self.args.model_json_schema(),
        }


@dataclass(frozen=True)
class AgentResponse:
    text: str
    output: BaseModel | None = None


async def run_agent(
    provider: Provider, prompt: str, content: str | list, tools: tuple[Tool, ...],
    *, result_schema: type[BaseModel] | None = None, require_result: bool = True,
    audit: Callable[[dict], None] = lambda _: None, max_turns: int = 12,
    on_result_start: Callable[[], None] | None = None,
) -> AgentResponse:
    history = [{"role": "user", "content": content}]
    allowed = {tool.name: tool for tool in tools}
    specifications = [tool.specification() for tool in tools]
    if result_schema:
        specifications.append({
            "name": "submit_result", "description": "Submit the completed structured result.",
            "input_schema": result_schema.model_json_schema(),
        })
    observe_result = getattr(provider, "complete_observing_result", None) if on_result_start else None
    for _ in range(max_turns):
        if observe_result is None:
            reason, blocks = await provider.complete(prompt, list(history), specifications)
        else:
            reason, blocks = await observe_result(prompt, list(history), specifications, on_result_start)
        if reason == "max_tokens":
            raise ValueError("Claude reached the configured output limit")
        calls = [block for block in blocks if block["type"] == "tool_use"]
        if not calls:
            if result_schema and require_result:
                raise ValueError("Claude did not submit the required structured result")
            return AgentResponse("".join(b.get("text", "") for b in blocks if b["type"] == "text"))
        history.append({"role": "assistant", "content": blocks})
        results = []
        output = None
        for call in calls:
            name, call_id = call["name"], call["id"]
            audit({"type": "TOOL_CALL_START", "toolCallId": call_id, "toolCallName": name})
            started = monotonic_ns()
            try:
                if name == "submit_result" and result_schema:
                    output = result_schema.model_validate(call["input"])
                    result = {"accepted": True}
                elif name in allowed:
                    tool = allowed[name]
                    result = await tool.function(tool.args.model_validate(call["input"]))
                else:
                    raise ValueError("Tool not registered for this role")
                payload = {"type": "tool_result", "tool_use_id": call_id,
                           "content": json.dumps(result, allow_nan=False)}
                status = "completed"
            except (ValidationError, ValueError, KeyError) as error:
                payload = {"type": "tool_result", "tool_use_id": call_id, "is_error": True,
                           "content": str(error)}
                status = "failed"
            audit({"type": "CUSTOM", "name": "tool.status",
                   "value": {"call_id": call_id, "name": name, "status": status,
                             "duration_ms": (monotonic_ns() - started) // 1_000_000}})
            audit({"type": "TOOL_CALL_END", "toolCallId": call_id})
            results.append(payload)
        if output is not None:
            return AgentResponse("", output)
        history.append({"role": "user", "content": results})
    raise ValueError("Agent exhausted its tool turn limit")


def job_audit(jobs: Jobs, job: Job):
    def send(payload):
        jobs.progress(job, payload)

    return send
