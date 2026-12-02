from typing import Literal

from pydantic import Field

from backend.app.domain.geometry import Contract, Identifier, Vector


class Binding(Contract):
    field_id: Identifier
    measure: Literal[
        "extent", "cylinder-diameter", "cylinder-depth", "cylinder-coordinate",
        "pocket-extent", "pocket-offset", "pocket-depth", "pocket-wall",
    ]
    axis: Literal[0, 1, 2] | None = None
    centre_mm: Vector | None = None
    datum: Literal["min", "max"] | None = None


class BuildProposal(Contract):
    script: str = Field(min_length=1, max_length=40000)
    parameters_mm: dict[Identifier, float]
    bindings: tuple[Binding, ...] = ()
