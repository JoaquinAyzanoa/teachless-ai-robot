"""Load the one executable cell behind the demo catalog."""

import json
from pathlib import Path
from typing import Literal

from pydantic import PositiveFloat, TypeAdapter, model_validator

from backend.app.domain.geometry import Contract, Identifier, Pose
from backend.app.domain.simulation import GripRecoveryProcedure
from backend.app.infra.settings import ROOT

FIXTURE_DIR = ROOT / "fixtures/cell/v1"
CURRENT_CELL_VERSION = "cell-v3"


def cell_layout(cell_version: str) -> Path:
    if cell_version == "cell-v1":
        return FIXTURE_DIR
    if cell_version == "cell-v2":
        return FIXTURE_DIR.with_name("v2")
    if cell_version == "cell-v3":
        return FIXTURE_DIR.with_name("v3")
    raise ValueError(f"Unsupported cell version {cell_version}")


def cell_scene_path(cell_version: str) -> Path:
    return cell_layout("cell-v2" if cell_version == "cell-v3" else cell_version) / "scene.xml"


def scenario_path(cell_version: str) -> Path:
    layout = cell_layout(cell_version)
    return (layout if cell_version == "cell-v3" else FIXTURE_DIR) / "scenarios.json"


def grip_recovery(cell_version: str) -> GripRecoveryProcedure | None:
    path = cell_layout(cell_version) / "grip-recovery.json"
    if not path.is_file():
        return None
    procedure = GripRecoveryProcedure.model_validate_json(path.read_bytes())
    if procedure.cell_version != cell_version:
        raise ValueError("Grip procedure belongs to a different cell")
    return procedure


def gradual_grip_settings(cell_version: str):
    procedure = grip_recovery(cell_version)
    if procedure is None:
        raise ValueError("This cell has no gradual grip procedure")
    return procedure.settings


class ProgramChoice(Contract):
    id: Identifier
    label: str


class RobotChoice(Contract):
    id: Identifier
    label: str
    programs: tuple[ProgramChoice, ...]


class Catalog(Contract):
    cell_version: Identifier
    program_id: Identifier
    robots: tuple[RobotChoice, ...]

    def resolve(self, robot_id: str, program_id: str) -> dict:
        for robot in self.robots:
            for program in robot.programs:
                if robot.id == robot_id and program.id == program_id:
                    return {
                        "robot_id": robot.id, "robot_label": robot.label,
                        "program_id": program.id, "program_label": program.label,
                        "cell_version": self.cell_version, "reference_program_id": self.program_id,
                    }
        raise ValueError("Choose a robot and one of its programs")


class Scenario(Contract):
    scenario_id: Identifier
    tray_position: Literal["A", "B"]
    orientation: Literal["base", "base0", "base90", "left", "right", "preview"]
    yaw_deg: int | None = None
    support_face: Identifier
    pose: Pose

    @model_validator(mode="after")
    def check_labels(self):
        suffix = "" if self.yaw_deg is None else f"-{'m' if self.yaw_deg < 0 else 'p'}{abs(self.yaw_deg)}"
        if self.scenario_id != f"{self.tray_position}-{self.orientation}{suffix}":
            raise ValueError("Scenario ID does not match the tray and orientation")
        if (self.pose.parent, self.pose.child) != (f"tray-{self.tray_position}", "part"):
            raise ValueError("Pose must map part to its tray position")
        return self


class Profile(Contract):
    profile_id: Identifier
    cad_mm: PositiveFloat
    sketch_mm: PositiveFloat
    position_mm: PositiveFloat
    angle_deg: PositiveFloat
    clearance_mm: PositiveFloat
    sample_mm: PositiveFloat
    sample_joint_deg: PositiveFloat


class RobotPolicy(Contract):
    policy_id: Identifier
    workspace_z_mm: tuple[float, float]
    workspace_radius_mm: PositiveFloat
    gripper_aperture_mm: tuple[PositiveFloat, PositiveFloat]
    grasp_offset_base_mm: PositiveFloat
    grasp_offset_side_mm: PositiveFloat
    fixture_retreat_mm: PositiveFloat
    corrected_tool_retreat_mm: PositiveFloat
    transfer_overhead_mm: PositiveFloat
    empty_travel_headroom_mm: PositiveFloat
    max_contact_penetration_mm: PositiveFloat
    max_support_gap_mm: PositiveFloat

    @model_validator(mode="after")
    def ordered_limits(self):
        if self.workspace_z_mm[0] >= self.workspace_z_mm[1]:
            raise ValueError("Invalid workspace height range")
        if self.gripper_aperture_mm[0] >= self.gripper_aperture_mm[1]:
            raise ValueError("Invalid gripper aperture range")
        return self


class PartBinding(Contract):
    revision_id: Identifier
    support_faces: tuple[Identifier, ...]
    grasp_faces: tuple[Identifier, Identifier]
    part_frame: Pose
    confirmed: bool = False

    def valid_for(self, revision_id: str, available_faces: set[str]) -> bool:
        faces = set(self.support_faces) | set(self.grasp_faces)
        return self.confirmed and self.revision_id == revision_id and faces <= available_faces


def catalog() -> Catalog:
    return Catalog.model_validate_json((FIXTURE_DIR / "catalog.json").read_bytes())


def scenarios(cell_version=CURRENT_CELL_VERSION) -> tuple[Scenario, ...]:
    values = TypeAdapter(tuple[Scenario, ...]).validate_json(
        scenario_path(cell_version).read_bytes()
    )
    poses = (
        {"base-m8", "base-m4", "base-p4", "base-p8"} if cell_version == "cell-v3"
        else {"base0", "base90", "left", "right"}
    )
    expected = {f"{position}-{pose}" for position in ("A", "B") for pose in poses}
    if len(values) != len(expected) or {value.scenario_id for value in values} != expected:
        raise ValueError("The reference cell requires exactly eight distinct scenarios")
    return values


def frames(cell_version=CURRENT_CELL_VERSION) -> dict[str, Pose]:
    values = TypeAdapter(list[Pose]).validate_json((cell_layout(cell_version) / "frames.json").read_bytes())
    result = {value.child: value for value in values}
    if set(result) != {"tray-A", "tray-B", "base", "seat"} or len(result) != len(values):
        raise ValueError("Reference frames are incomplete or duplicated")
    if any(value.parent != "cell" for value in values):
        raise ValueError("Reference frames must be relative to the cell")
    return result


def profile() -> Profile:
    return Profile.model_validate_json((FIXTURE_DIR / "profile.json").read_bytes())


def robot_policy() -> RobotPolicy:
    return RobotPolicy.model_validate_json((FIXTURE_DIR / "robot-policy.json").read_bytes())


def reference_program():
    return json.loads((FIXTURE_DIR / "program.json").read_text())


def load_scene(vendor: Path = ROOT / "data/menagerie", *, cell_version=CURRENT_CELL_VERSION):
    import mujoco

    cell = mujoco.MjSpec.from_file(str(cell_scene_path(cell_version)))
    arm = mujoco.MjSpec.from_file(str(vendor / "universal_robots_ur5e/ur5e.xml"))
    tool = mujoco.MjSpec.from_file(str(vendor / "robotiq_2f85/2f85.xml"))
    arm.option.cone = cell.option.cone
    arm.option.impratio = cell.option.impratio
    arm.attach(tool, site=arm.site("attachment_site"), prefix="gripper/")
    cell.attach(arm, site=cell.site("arm_mount"), prefix="robot/")
    return cell
