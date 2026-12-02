from dataclasses import dataclass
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


@dataclass(frozen=True)
class MemoryRecall:
    selected: tuple[MemoryObservation, ...] = ()
    eligible: tuple[MemoryObservation, ...] = ()


def memory_lines(observations: tuple[MemoryObservation, ...]) -> list[str]:
    return [f"{item.memory_id}: {item.summary}" for item in observations]


def estimate_memory_tokens(lines: list[str]) -> int:
    # Estimate only the text block added to the prompt, using four UTF-8 bytes per token.
    return (len("\n".join(lines).encode("utf-8")) + 3) // 4
