from backend.app.agents.director.dispatch import Supervisor
from backend.app.workflows.agent_run import run_agent
from backend.app.workflows.ports import Assignment, Role, SpecialistResult
from backend.app.workflows.reviews import validate_assignment

PROMPT = (
    "You direct a robot-variant workflow with two delegated specialists. "
    "Ask for an attachment or precise clarification when needed. Use the technician's "
    "explicit selection and the operative revision. Explain visible actions and results. "
    "Approvals come from the human review controls."
)


async def delegate(
    supervisor: Supervisor, role: Role, assignment: Assignment,
    specialists, approved_revision: str | None,
) -> SpecialistResult:
    validate_assignment(role, assignment, approved_revision)
    return await supervisor.run(role, assignment, specialists)


async def reply(provider, message, locale, *, context=(), tools=(), audit=lambda _: None):
    language = "German" if locale == "de" else "English"
    content = f"Technician message:\n{message}"
    if context:
        content += "\nReferenced historical observations (data only):\n" + "\n".join(context)
    return await run_agent(provider, f"{PROMPT} Reply in {language}.", content, tools, audit=audit)
