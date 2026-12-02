import json

from backend.app.infra.settings import ServiceSettings
from backend.app.workflows.agent_run import run_agent

PROMPT = (
    "You are the CAD specialist. Use measured geometry and the selected parameter. "
    "A confirmed datum determines what stays fixed. Ask for clarification when ambiguous. "
    "When tools identify a correctable discrepancy, use it to construct and verify a correction."
)


async def cad_attempts(operation, *, max_attempts=None, audit=lambda _: None):
    limit = max_attempts if max_attempts is not None else ServiceSettings().cad_max_attempts
    previous = None
    last_diagnostic = None
    identical = 0
    for attempt in range(1, limit + 1):
        previous = await operation(attempt, previous)
        diagnostic = previous.get("diagnostic")
        audit({"type": "CUSTOM", "name": "cad.attempt", "value": {
            "attempt": attempt, "limit": limit, "status": previous["status"],
            "diagnostic": diagnostic,
        }})
        if previous["status"] in ("passed", "needs_input"):
            return {**previous, "attempts": attempt}
        signature = json.dumps(diagnostic, sort_keys=True)
        identical = identical + 1 if signature == last_diagnostic else 1
        last_diagnostic = signature
        if identical >= 4:
            return {**previous, "attempts": attempt, "stop_reason": "no_progress"}
    return {**previous, "attempts": limit, "stop_reason": "attempt_limit"}


async def solve(provider, content, tools, output, audit, *, on_result_start=None):
    return await run_agent(provider, PROMPT, content, tools, result_schema=output,
                           audit=audit, on_result_start=on_result_start)
