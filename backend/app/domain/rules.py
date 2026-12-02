from typing import Annotated, Literal

from pydantic import Field, model_validator

from backend.app.domain.geometry import Contract, Identifier


class Constant(Contract):
    op: Literal["constant"]
    value_mm: float


class Input(Contract):
    op: Literal["field"]
    id: Literal["part.length", "part.height", "part.width"]


class Scale(Contract):
    op: Literal["scale"]
    factor: float
    arg: "Expression"


class Sum(Contract):
    op: Literal["add"]
    left: "Expression"
    right: "Expression"


class Difference(Contract):
    op: Literal["subtract"]
    left: "Expression"
    right: "Expression"


Expression = Annotated[Constant | Input | Scale | Sum | Difference, Field(discriminator="op")]
Scale.model_rebuild()
Sum.model_rebuild()
Difference.model_rebuild()


class Rule(Contract):
    rule_id: Identifier
    rule_revision: Identifier
    target: Literal["grasp.x", "tray_approach.z"]
    frame: Literal["part", "tray"]
    unit: Literal["mm"]
    expr: Expression
    contexts: tuple[str, ...] = ()
    explanation: str = Field(min_length=1, max_length=700)

    @model_validator(mode="after")
    def check_frame(self):
        if self.frame != {"grasp.x": "part", "tray_approach.z": "tray"}[self.target]:
            raise ValueError("Rule frame must match its target")
        return self


class RuleProposals(Contract):
    rules: tuple[Rule, ...] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def unique(self):
        if len({r.rule_id for r in self.rules}) != len(self.rules):
            raise ValueError("Rule IDs must be unique within a proposal")
        return self


class RuleDecision(Contract):
    rule_id: Identifier
    rule_revision: Identifier
    status: Literal["accept", "reject"]
    reason: str = Field(default="", max_length=1000)


class ReviewRules(Contract):
    artifact_id: Identifier
    review_id: Identifier
    decisions: tuple[RuleDecision, ...] = Field(min_length=1, max_length=12)
