from math import dist, isfinite
from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, TypeAdapter

from backend.app.domain.geometry import Contract, Identifier
from backend.app.domain.revisions import Dimension, Feature, FeatureSignature, PartRevision


class Selection(Contract):
    revision_id: Identifier
    view_id: Identifier
    feature_id: Identifier
    parameter_id: Identifier
    dimension_id: Identifier | None = None
    reference_id: Identifier | None = None


class AddEdit(Selection):
    operation: Literal["add"]
    amount_mm: float


class SetEdit(Selection):
    operation: Literal["set"]
    amount_mm: PositiveFloat


EditCommand = Annotated[AddEdit | SetEdit, Field(discriminator="operation")]
EDIT_COMMAND = TypeAdapter(EditCommand)


class NeedsReference(ValueError):
    def __init__(self, candidates: tuple[str, ...]):
        super().__init__("Select a fixed geometric reference")
        self.candidates = candidates


def resolve_dimension(selection: Selection, revision: PartRevision) -> Dimension:
    if selection.revision_id != revision.revision_id:
        raise ValueError("Selection belongs to another revision")
    candidates = [
        d for d in revision.dimensions
        if (d.view_id, d.feature_id, d.parameter_id)
        == (selection.view_id, selection.feature_id, selection.parameter_id)
        and (selection.dimension_id is None or d.dimension_id == selection.dimension_id)
    ]
    if len(candidates) != 1:
        raise ValueError("Selection must identify exactly one dimension")
    return candidates[0]


def resolve_edit(command: EditCommand, revision: PartRevision) -> tuple[float, str | None]:
    dimension = resolve_dimension(command, revision)
    reference = command.reference_id or dimension.fixed_reference_id
    if reference is not None and reference not in dimension.reference_ids:
        raise ValueError("Reference does not belong to the selected dimension")
    if reference is None and len(dimension.reference_ids) == 1:
        reference = dimension.reference_ids[0]
    elif reference is None and dimension.reference_ids:
        raise NeedsReference(dimension.reference_ids)
    feature = next(f for f in revision.features if f.feature_id == dimension.feature_id)
    old = feature.parameters_mm[dimension.parameter_id]
    target = old + command.amount_mm if command.operation == "add" else command.amount_mm
    if not isfinite(target) or target <= 0:
        raise ValueError("Resulting dimension must be finite and positive")
    return target, reference


def fixed_interval(lo: float, hi: float, length: float, reference: str) -> tuple[float, float]:
    if reference == "min":
        return lo, lo + length
    if reference == "max":
        return hi - length, hi
    if reference == "center":
        midpoint = (lo + hi) / 2
        return midpoint - length / 2, midpoint + length / 2
    raise ValueError("Unknown fixed reference for interval")


def match_features(
    signature: FeatureSignature, candidates: tuple[Feature, ...], tolerance_mm: float,
    *, compare_radius: bool = True,
) -> tuple[str, ...]:
    """Return all compatible feature IDs; the caller must resolve ambiguity."""
    return tuple(
        feature.feature_id for feature in candidates
        if feature.signature.kind == signature.kind
        and feature.signature.adjacent_kinds == signature.adjacent_kinds
        and dist(feature.signature.centre_mm, signature.centre_mm) <= tolerance_mm
        and (
            feature.signature.axis is None and signature.axis is None
            or feature.signature.axis is not None and signature.axis is not None
            and min(dist(feature.signature.axis, signature.axis),
                    dist(feature.signature.axis, tuple(-x for x in signature.axis))) <= 1e-6
        )
        and (
            not compare_radius
            or feature.signature.radius_mm is None and signature.radius_mm is None
            or feature.signature.radius_mm is not None and signature.radius_mm is not None
            and abs(feature.signature.radius_mm - signature.radius_mm) <= tolerance_mm
        )
    )
