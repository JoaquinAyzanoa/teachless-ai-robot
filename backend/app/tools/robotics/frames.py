from itertools import product

import numpy as np
from scipy.spatial.transform import Rotation

from backend.app.tools.cell import frames, gradual_grip_settings, robot_policy
from backend.app.tools.robotics.gripper import pad_contact_height
from backend.app.tools.robotics.reach import home_configuration, tcp_pose


def transform_points(program, scenario, model, *, cell_frames=None, grasp=None):
    policy = robot_policy()
    cell_frames = cell_frames or frames(program.cell_version)
    if program.scenario_input == "fixed-pickup":
        return fixed_pickup_targets(program, model, cell_frames, policy)
    tray = cell_frames[scenario.pose.parent]
    part = tray.compose(scenario.pose)
    seat = placement_pose(program, part, cell_frames)
    rotation = Rotation.from_euler("x", 180, degrees=True)
    if scenario.orientation == "base90":
        rotation = Rotation.from_euler("z", 90, degrees=True) * rotation
    elif scenario.orientation == "right" and scenario.tray_position == "A":
        rotation = Rotation.from_euler("z", 180, degrees=True) * rotation
    part_rotation = part.rotation
    grasp_point = next(point for point in program.points if point.point_id == "grasp")
    targets = {}
    home, home_rotation = tcp_pose(model, home_configuration(model))
    for point in program.points:
        position, orientation = np.asarray(point.xyz_mm), Rotation.from_quat(point.xyzw)
        if point.frame_id == "home":
            position, orientation = home, home_rotation
        elif point.frame_id == "part":
            position = np.asarray(part.apply(point.xyz_mm))
            orientation = rotation if point.orientation_mode == "support_down" else part_rotation * orientation
            if point.orientation_mode == "support_down":
                position[2] += (
                    policy.grasp_offset_side_mm if scenario.orientation in ("left", "right")
                    else policy.grasp_offset_base_mm
                )
        elif point.frame_id == "tray":
            grasp_xy = part.apply(grasp_point.xyz_mm)
            position = np.asarray([*grasp_xy[:2], tray.xyz_mm[2] + position[2]])
            orientation = rotation
        targets[point.point_id] = (position, orientation)
    if grasp is not None:
        first, second = [np.asarray(part.apply(point)) for point in grasp.contact_points_mm]
        closing = (second - first) / grasp.width_mm
        down = np.array([0, 0, -1.])
        if closing @ rotation.as_matrix()[:, 1] < -1e-8:
            closing = -closing
        grip_rotation = Rotation.from_matrix(np.column_stack((np.cross(closing, down), closing, down)))
        grip_position = (first + second) / 2 - down * pad_contact_height(model, grasp.width_mm)
        approach = targets["tray_approach"][0][2]
        approach_position = np.array([*grip_position[:2], max(approach, grip_position[2] + policy.transfer_overhead_mm)])
        targets["grasp"] = grip_position, grip_rotation
        targets["tray_approach"] = approach_position, grip_rotation

    grasp_position, grasp_rotation = targets["grasp"]
    offset = grasp_rotation.inv().apply(np.asarray(part.xyz_mm) - grasp_position)
    orientation = grasp_rotation.inv() * part.rotation
    targets.update(seat_targets(seat, offset, orientation, bool(program.transfer_height_mm), policy))
    return targets


def fixed_pickup_targets(program, model, cell_frames, policy):
    a, b = (np.asarray(cell_frames[f"tray-{position}"].xyz_mm) for position in ("A", "B"))
    pickup = (a + b) / 2
    length, width, height = program.part_size_mm
    points = {point.point_id: point.xyz_mm for point in program.points}
    pickup[0] += points["grasp"][0] - length / 2
    pickup[2] += height + pad_contact_height(model, width) - 2
    if program.grip_profile == "gradual":
        settings = program.grip_settings or gradual_grip_settings(program.cell_version)
        pickup[2] -= settings.grip_depth_mm
    headroom = max(points["tray_approach"][2], pickup[2] - a[2] + policy.transfer_overhead_mm)
    approach = np.array([*pickup[:2], a[2] + headroom])
    seat = np.asarray(cell_frames["seat"].xyz_mm).copy()
    seat[2] += pickup[2] - a[2]
    rotation = Rotation.from_euler("x", 180, degrees=True)
    return {
        "safe": tcp_pose(model, home_configuration(model)),
        "grasp": (pickup, rotation),
        "tray_approach": (approach, rotation),
        "seat": (seat, rotation),
        "seat_approach": (seat + [0, 0, policy.fixture_retreat_mm], rotation),
    }


def seat_targets(seat, tcp_to_part_offset, tcp_to_part_rotation, along_tool_axis, policy):
    rotation = seat.rotation * tcp_to_part_rotation.inv()
    position = np.asarray(seat.xyz_mm) - rotation.apply(tcp_to_part_offset)
    retreat = (
        -rotation.apply([0, 0, 1]) * policy.corrected_tool_retreat_mm if along_tool_axis
        else np.array([0, 0, policy.fixture_retreat_mm])
    )
    return {"seat": (position, rotation), "seat_approach": (position + retreat, rotation)}


def rotated_bounds(rotation, dimensions):
    corners = rotation.apply(list(product(*[(0, value) for value in dimensions])))
    return np.min(corners, axis=0), np.max(corners, axis=0)


def placement_pose(program, part, cell_frames):
    seat = cell_frames["seat"]
    if program.cell_version == "cell-v1":
        return seat
    low, high = rotated_bounds(part.rotation, program.part_size_mm)
    offset = np.r_[((low + high) / 2)[:2], low[2]]
    return seat.model_copy(update={"xyz_mm": tuple(np.asarray(seat.xyz_mm) - offset), "xyzw": part.xyzw})


def fit_support(scenario, dimensions):
    pose = scenario.pose
    low, high = rotated_bounds(pose.rotation, dimensions)
    xy = pose.xyz_mm[:2]
    if scenario.yaw_deg is not None:
        # Current scenarios specify the center of the footprint on the tray.
        xy = np.asarray(xy) - ((low + high) / 2)[:2]
    z = -float(low[2])
    updated = pose.model_copy(update={"xyz_mm": (*xy, z)})
    return scenario.model_copy(update={"pose": updated})
