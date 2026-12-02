from backend.app.workflows.agent_run import run_agent

PROMPT = (
    "You investigate rules that explain the provided historical robot programs. "
    "Report the affected field, frame, units, scope, formula and sources. "
    "Treat memories as leads. Use the provided tools to verify claims and report counterexamples. "
    "Treat hardware capacity as a fixed cell constraint enforced by deterministic checks. "
    "Historical programming rules never override tool aperture or tray limits. "
    "Only the technician can approve a rule."
)


async def investigate(provider, content, tools, output, audit):
    return await run_agent(provider, PROMPT, content, tools, result_schema=output, audit=audit)
