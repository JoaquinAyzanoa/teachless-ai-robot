from typing import Literal

from pydantic import model_validator

from backend.app.domain.geometry import Contract, Identifier, Vector


class FeatureSignature(Contract):
    kind: Identifier
    centre_mm: Vector
    axis: Vector | None = None
    radius_mm: float | None = None
    adjacent_kinds: tuple[str, ...] = ()


class Feature(Contract):
    feature_id: Identifier
    signature: FeatureSignature
    parameters_mm: dict[Identifier, float]


class Datum(Contract):
    reference_id: Identifier
    revision_id: Identifier
    kind: Literal["min", "max", "center", "axis"]
    source: Literal["drawing", "technician"]


class Dimension(Contract):
    dimension_id: Identifier
    view_id: Identifier
    feature_id: Identifier
    parameter_id: Identifier
    reference_ids: tuple[Identifier, ...] = ()
    fixed_reference_id: Identifier | None = None


class PartRevision(Contract):
    part_id: Identifier
    revision_id: Identifier
    parent_revision_id: Identifier | None = None
    features: tuple[Feature, ...]
    dimensions: tuple[Dimension, ...] = ()
    datums: tuple[Datum, ...] = ()

    @model_validator(mode="after")
    def validate_references(self):
        features = {feature.feature_id: feature for feature in self.features}
        datums = {datum.reference_id: datum for datum in self.datums}
        if len(features) != len(self.features) or len(datums) != len(self.datums):
            raise ValueError("Duplicate feature or datum ID")
        if any(d.revision_id != self.revision_id for d in self.datums):
            raise ValueError("Datum belongs to another revision")
        if len({d.dimension_id for d in self.dimensions}) != len(self.dimensions):
            raise ValueError("Duplicate dimension ID")
        for dimension in self.dimensions:
            feature = features.get(dimension.feature_id)
            if feature is None or dimension.parameter_id not in feature.parameters_mm:
                raise ValueError("Dimension parameter does not belong to its feature")
            if any(key not in datums for key in dimension.reference_ids):
                raise ValueError("Unknown datum")
            if dimension.fixed_reference_id and dimension.fixed_reference_id not in dimension.reference_ids:
                raise ValueError("Fixed reference must be one of the dimension references")
        return self
