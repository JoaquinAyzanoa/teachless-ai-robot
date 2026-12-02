from typing import Annotated, Literal

from pydantic import Field, PositiveFloat, model_validator

from backend.app.domain.geometry import Contract, Identifier, Quaternion, Vector
from backend.app.domain.grasp import SupportProposal
from backend.app.domain.rules import Rule
from backend.app.domain.simulation import GripSettings


class ProgramPoint(Contract):
    point_id: Identifier
    frame_id: Literal["cell", "part", "tray", "seat", "home"]
    xyz_mm: Vector
    xyzw: Quaternion = (0, 0, 0, 1)
    orientation_mode: Literal["fixed", "support_down", "seat_from_grasp"] = "fixed"


class JointMove(Contract):
    id: Identifier
    kind: Literal["move_joint"]
    target: Identifier
    speed_rad_s: PositiveFloat = 0.6


class LinearMove(Contract):
    id: Identifier
    kind: Literal["move_linear"]
    target: Identifier
    speed_mm_s: PositiveFloat = 80


class Grip(Contract):
    id: Identifier
    kind: Literal["open_gripper", "close_gripper"]


Action = Annotated[JointMove | LinearMove | Grip, Field(discriminator="kind")]


class ProgramV1(Contract):
    schema_version: Literal["program.v1"] = "program.v1"
    id: Identifier
    revision: Identifier
    cell_version: Identifier
    geometry_revision: Identifier
    rule_set_id: Identifier
    profile_id: Identifier
    length_unit: Literal["mm"] = "mm"
    angular_unit: Literal["rad"] = "rad"
    quaternion_order: Literal["xyzw"] = "xyzw"
    transform_direction: Literal["child-to-parent"] = "child-to-parent"
    scenario_input: Literal["part-pose-in-tray", "fixed-pickup"] = "part-pose-in-tray"
    part_size_mm: Vector
    transfer_height_mm: PositiveFloat | None = None
    grasp_supports: tuple[SupportProposal, ...] | None = None
    gripper_control: Literal["bilateral-contact", "self-centering-contact"] | None = None
    grip_profile: Literal["standard", "gradual"] = "standard"
    grip_settings: GripSettings | None = None
    points: tuple[ProgramPoint, ...]
    actions: tuple[Action, ...]

    @model_validator(mode="after")
    def consistent(self):
        points = {p.point_id for p in self.points}
        if len(points) != len(self.points) or any(v <= 0 for v in self.part_size_mm):
            raise ValueError("Invalid program points or part size")
        if len({action.id for action in self.actions}) != len(self.actions):
            raise ValueError("Duplicate action ID")
        for action in self.actions:
            if isinstance(action, (JointMove, LinearMove)) and action.target not in points:
                raise ValueError("Move target is absent from the program")
        if (self.scenario_input == "fixed-pickup") != (self.gripper_control == "self-centering-contact"):
            raise ValueError("Fixed pickup requires the self-centering contact controller")
        if self.grip_profile == "gradual" and self.scenario_input != "fixed-pickup":
            raise ValueError("The gradual grip profile requires fixed pickup")
        if self.grip_settings is not None and self.grip_profile != "gradual":
            raise ValueError("Explicit grip settings require the gradual profile")
        return self


class CorrectRule(Contract):
    rule_set_id: Identifier
    rule: Rule
    reason: str = Field(min_length=1, max_length=1000)
