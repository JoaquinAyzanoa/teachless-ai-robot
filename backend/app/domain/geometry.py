from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from scipy.spatial.transform import Rotation

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Vector = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True)


class Pose(Contract):
    """Rigid transform mapping coordinates from child to parent."""

    parent: Identifier
    child: Identifier
    xyz_mm: Vector
    xyzw: Quaternion

    @field_validator("xyzw")
    @classmethod
    def unit_quaternion(cls, value: Quaternion) -> Quaternion:
        if not np.isclose(np.linalg.norm(value), 1.0, atol=1e-8, rtol=0):
            raise ValueError("Quaternion must have unit norm")
        return value

    @model_validator(mode="after")
    def identity_in_same_frame(self):
        if self.parent == self.child and (
            np.linalg.norm(self.xyz_mm) > 1e-8 or self.rotation.magnitude() > 1e-8
        ):
            raise ValueError("A transform from a frame to itself must be identity")
        return self

    @property
    def rotation(self) -> Rotation:
        return Rotation.from_quat(self.xyzw)

    def apply(self, point_mm: Vector) -> Vector:
        return tuple(self.rotation.apply(point_mm) + self.xyz_mm)

    def compose(self, other: "Pose") -> "Pose":
        if self.child != other.parent:
            raise ValueError("Intermediate frames must match")
        return Pose(
            parent=self.parent, child=other.child, xyz_mm=self.apply(other.xyz_mm),
            xyzw=tuple((self.rotation * other.rotation).as_quat()),
        )

    def inverse(self) -> "Pose":
        rotation = self.rotation.inv()
        return Pose(
            parent=self.child, child=self.parent,
            xyz_mm=tuple(rotation.apply(-np.asarray(self.xyz_mm))),
            xyzw=tuple(rotation.as_quat()),
        )


def millimetres(value: float, unit: Literal["mm", "cm", "in"]) -> float:
    return value * {"mm": 1.0, "cm": 10.0, "in": 25.4}[unit]
