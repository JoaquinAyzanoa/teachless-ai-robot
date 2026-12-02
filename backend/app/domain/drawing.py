from typing import Literal

from pydantic import PositiveFloat, model_validator

from backend.app.domain.geometry import Contract, Identifier, Vector


class DrawingDimension(Contract):
    dimension_id: Identifier
    feature_id: Identifier
    parameter_id: Identifier
    view_id: Identifier
    label: str
    value_mm: PositiveFloat
    hit_box: tuple[float, float, PositiveFloat, PositiveFloat]
    reference_options: tuple[Literal["min", "max", "center", "axis"], ...]
    anchors_mm: tuple[Vector, Vector]
    projected_anchors: tuple[tuple[float, float], tuple[float, float]]
    axis: Literal[0, 1, 2] | None = None
    face_id: Identifier | None = None
    center_mm: Vector | None = None
    axis_vector: Vector | None = None
    pocket_bounds_mm: tuple[Vector, Vector] | None = None
    selection_segments: tuple[tuple[tuple[float, float], tuple[float, float]], ...] = ()


class DrawingMap(Contract):
    revision_id: Identifier
    sheet_version: Literal[1, 2] | None = None
    width: PositiveFloat
    height: PositiveFloat
    dimensions: tuple[DrawingDimension, ...]

    @model_validator(mode="after")
    def unique_links(self):
        if (len({d.dimension_id for d in self.dimensions}) != len(self.dimensions)
                or len({(d.feature_id, d.parameter_id) for d in self.dimensions}) != len(self.dimensions)):
            raise ValueError("Drawing has duplicate dimension links")
        return self

    def dimension(self, dimension_id: str) -> DrawingDimension:
        for dimension in self.dimensions:
            if dimension.dimension_id == dimension_id:
                return dimension
        raise ValueError("Select exactly one dimension in the active drawing")
