from math import isfinite
from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, TypeAdapter, model_validator

from backend.app.domain.geometry import Contract, Identifier, millimetres


class Region(Contract):
    xmin: float = Field(ge=0, le=1)
    ymin: float = Field(ge=0, le=1)
    xmax: float = Field(ge=0, le=1)
    ymax: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.xmin >= self.xmax or self.ymin >= self.ymax:
            raise ValueError("Region must have positive width and height")
        return self


class Measure(Contract):
    field_id: Identifier
    feature_id: Identifier
    label: str
    region: Region


class Numeric(Measure):
    kind: Literal["numeric"]
    value: PositiveFloat
    unit: Literal["mm", "cm", "in"]
    source: Literal["drawing", "technician"] = "drawing"

    @model_validator(mode="after")
    def finite_mm(self):
        if not isfinite(self.value_mm):
            raise ValueError("The converted measurement is out of range")
        return self

    @property
    def value_mm(self):
        return millimetres(self.value, self.unit)


class Through(Measure):
    kind: Literal["through"]
    source: Literal["drawing", "technician"] = "drawing"


class SketchPoint(Contract):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class SketchDimensionGuide(Contract):
    start: SketchPoint
    end: SketchPoint
    line_at: SketchPoint | None = None
    kind: Literal["distance", "diameter"] = "distance"

    @model_validator(mode="after")
    def distinct_endpoints(self):
        if self.start == self.end:
            raise ValueError("A dimension needs two distinct anchors")
        return self


class Unknown(Measure):
    kind: Literal["unknown"]
    allow_through: bool = False
    dimension_guide: SketchDimensionGuide | None = None


Observation = Annotated[Numeric | Through | Unknown, Field(discriminator="kind")]


class Sketch(Contract):
    views: tuple[str, ...] = Field(min_length=1)
    observations: tuple[Observation, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_fields(self):
        if len({item.field_id for item in self.observations}) != len(self.observations):
            raise ValueError("Duplicate observation field")
        return self


class NumericAnswer(Contract):
    kind: Literal["numeric"]
    value: PositiveFloat
    unit: Literal["mm", "cm", "in"]


class ThroughAnswer(Contract):
    kind: Literal["through"]


Answer = Annotated[NumericAnswer | ThroughAnswer, Field(discriminator="kind")]


class SketchAnswers(Contract):
    artifact_id: Identifier
    review_id: Identifier
    answers: dict[Identifier, Answer]


class SketchMessage(Contract):
    answers: dict[Identifier, Answer] = Field(default_factory=dict)
    question: str = Field("", max_length=600)
    reread: bool = False


def apply_answers(sketch: Sketch, answers: dict[str, Answer], *, partial=False) -> Sketch:
    missing = {item.field_id for item in sketch.observations if isinstance(item, Unknown)}
    if partial:
        if not answers or not answers.keys() <= missing:
            raise ValueError("Answer only the pending measurements")
    elif answers.keys() != missing:
        raise ValueError("Answer every missing measure on this card")
    observations = []
    for item in sketch.observations:
        if not isinstance(item, Unknown) or item.field_id not in answers:
            observations.append(item)
            continue
        answer = answers[item.field_id]
        if isinstance(answer, ThroughAnswer) and not item.allow_through:
            raise ValueError("Through-hole is unavailable for this measure")
        observations.append(TypeAdapter(Observation).validate_python({
            **item.model_dump(exclude={"allow_through", "dimension_guide"}),
            **answer.model_dump(), "source": "technician",
        }))
    return Sketch(views=sketch.views, observations=tuple(observations))
