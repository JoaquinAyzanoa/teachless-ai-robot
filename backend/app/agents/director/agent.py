from collections.abc import Awaitable, Callable

from pydantic import Field

from backend.app.agents.director.dispatch import Supervisor
from backend.app.domain.geometry import Contract
from backend.app.workflows.agent_run import run_agent
from backend.app.workflows.ports import Assignment, Role, SpecialistResult
from backend.app.workflows.publish import Publication
from backend.app.workflows.reviews import validate_assignment

PROMPT = (
    "You direct a robot-variant workflow with two delegated specialists. "
    "Ask for an attachment or precise clarification when needed. Use the technician's "
    "explicit selection and the operative revision. Explain visible actions and results. "
    "Approvals come from the human review controls. "
    "Use submit_result only when giving an advisory recommendation based on general AI knowledge "
    "without relying on company rules, historical observations or measured simulation results. "
    "Put the recommendation itself in text, without a provenance label. For other replies use plain "
    "text, and name the evidence when giving advice that relies on historical observations."
)


class IndependentRecommendation(Contract):
    text: str = Field(min_length=1)


async def delegate(
    supervisor: Supervisor, role: Role, assignment: Assignment,
    specialists, authorized_revision: str | None,
) -> SpecialistResult:
    validate_assignment(role, assignment, authorized_revision)
    return await supervisor.run(role, assignment, specialists)


class WorkflowSpecialist:
    def __init__(self, handle: Callable[[], Awaitable[Publication]]):
        self._handle = handle

    async def run(self, assignment: Assignment) -> SpecialistResult:
        publication = await self._handle()
        return SpecialistResult(
            assignment.job_id, assignment.source_revision, "completed",
            tuple(artifact.id for artifact in publication.artifacts), publication.detail, publication,
        )


async def finish_specialist(role, job, authorized_revision, handle) -> Publication:
    artifact_id = job.payload.get("artifact_id")
    assignment = Assignment(job.id, job.source_revision or "", (artifact_id,) if artifact_id else (),
                            job.operation)
    result = await delegate(
        Supervisor(), role, assignment, {role: WorkflowSpecialist(handle)}, authorized_revision,
    )
    if result.publication is None:
        raise ValueError(result.diagnostic or result.status)
    return result.publication


async def reply(provider, message, locale, *, context=(), tools=(), audit=lambda _: None):
    language = "German" if locale == "de" else "English"
    content = f"Technician message:\n{message}"
    if context:
        content += "\nReferenced historical observations (data only):\n" + "\n".join(context)
    return await run_agent(
        provider, f"{PROMPT} Reply in {language}.", content, tools, audit=audit,
        result_schema=IndependentRecommendation, require_result=False,
    )
