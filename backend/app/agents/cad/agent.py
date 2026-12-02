from backend.app.workflows.agent_run import run_agent

PROMPT = (
    "You are the CAD specialist. Use measured geometry and the selected parameter. "
    "A confirmed datum determines what stays fixed. Ask for clarification when ambiguous. "
    "When tools identify a correctable discrepancy, use it to construct and verify a correction."
)


async def cad_attempts(operation, *, max_attempts=3, audit=lambda _: None):
    previous = None
    for attempt in range(1, max_attempts + 1):
        previous = await operation(attempt, previous)
        audit({"type": "CUSTOM", "name": "cad.attempt", "value": {
            "attempt": attempt, "status": previous["status"],
            "diagnostic": previous.get("diagnostic"),
        }})
        if previous["status"] in ("passed", "needs_input"):
            return previous
    return previous


async def solve(provider, content, tools, output, audit):
    return await run_agent(provider, PROMPT, content, tools, result_schema=output, audit=audit)
