"""Route one assignment through the director."""

import asyncio
from collections.abc import Mapping

from backend.app.workflows.ports import Assignment, Role, Specialist, SpecialistResult


async def dispatch(
    role: Role, assignment: Assignment, specialists: Mapping[Role, Specialist]
) -> SpecialistResult:
    if role not in ("cad", "reglas"):
        raise ValueError(f"Unknown specialist: {role}")
    result = await specialists[role].run(assignment)
    if (result.job_id, result.source_revision) != (
        assignment.job_id, assignment.source_revision
    ):
        raise ValueError("Specialist returned a result for a different assignment")
    return result


class Supervisor:
    """Track and cancel specialist work without blocking the caller's event loop."""

    def __init__(self) -> None:
        self._active: dict[str, asyncio.Task[SpecialistResult]] = {}

    async def run(
        self, role: Role, assignment: Assignment, specialists: Mapping[Role, Specialist]
    ) -> SpecialistResult:
        job_id = assignment.job_id
        if job_id in self._active:
            raise ValueError(f"Job {job_id} is already running")
        task = asyncio.create_task(dispatch(role, assignment, specialists))
        self._active[job_id] = task
        try:
            result = await task
            if task.cancelling():
                return SpecialistResult(job_id, assignment.source_revision, "cancelled")
            return result
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return SpecialistResult(job_id, assignment.source_revision, "cancelled")
        finally:
            del self._active[job_id]

    def cancel(self, job_id: str) -> bool:
        task = self._active.get(job_id)
        return task.cancel() if task is not None else False
