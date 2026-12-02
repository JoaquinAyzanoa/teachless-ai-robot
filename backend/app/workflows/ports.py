"""Contracts shared by the director and its specialists."""

from dataclasses import dataclass
from typing import Literal, Protocol

Role = Literal["cad", "reglas"]
ResultStatus = Literal["completed", "needs_input", "failed", "cancelled"]


@dataclass(frozen=True)
class Assignment:
    job_id: str
    source_revision: str
    artifact_ids: tuple[str, ...]
    operation: str


@dataclass(frozen=True)
class SpecialistResult:
    job_id: str
    source_revision: str
    status: ResultStatus
    artifact_ids: tuple[str, ...] = ()
    diagnostic: str = ""


class Specialist(Protocol):
    async def run(self, assignment: Assignment) -> SpecialistResult: ...
