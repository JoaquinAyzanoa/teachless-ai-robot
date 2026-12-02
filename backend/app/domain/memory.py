from typing import Literal

from pydantic import Field

from backend.app.domain.geometry import Contract, Identifier


class MemoryObservation(Contract):
    memory_id: Identifier
    source_event_seq: int = Field(gt=0)
    session_id: Identifier
    cell_id: Identifier
    role: Literal["director", "cad", "reglas"]
    kind: Identifier
    subject_id: Identifier
    revision_id: Identifier
    scope: Literal["session", "cell"] = "session"
    summary: str = Field(min_length=1, max_length=1000)
    evidence_keys: tuple[Identifier, ...] = Field(min_length=1)
