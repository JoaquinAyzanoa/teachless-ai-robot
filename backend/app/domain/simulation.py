from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, model_validator

from backend.app.domain.geometry import Contract, Identifier


class ProcedureSource(Contract):
    kind: Literal["demo_validation", "plant_procedure"]
    reference: str = Field(min_length=1)
    detail: str = Field(min_length=1)


class GripSettings(Contract):
    grip_depth_mm: PositiveFloat
    stroke_per_second: Annotated[float, Field(gt=0, le=1)]
    contact_hold_s: PositiveFloat
    timeout_s: PositiveFloat

    @model_validator(mode="after")
    def valid_contact_window(self):
        if self.contact_hold_s >= self.timeout_s:
            raise ValueError("Contact hold must be shorter than the closure timeout")
        return self


class GripRecoveryProcedure(Contract):
    procedure_id: Identifier
    revision: Identifier
    cell_version: Identifier
    source: ProcedureSource
    step: Literal["close"]
    reasons: tuple[Literal["part did not center", "grasp contact missing"], ...]
    tray_penetration: bool
    grip_profile: Literal["gradual"]
    settings: GripSettings
    reason: str = Field(min_length=1)

    def matches(self, row: dict) -> bool:
        failure = row.get("diagnostic") or {}
        if row.get("status") != "failed" or failure.get("step") != self.step:
            return False
        reason = failure.get("reason")
        return reason in self.reasons or (self.tray_penetration and reason == "collision"
                                         and set(failure.get("geometries", ())) == {"tray", "piece_body"})
