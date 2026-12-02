"""Execute the same neutral program against an explicit part pose."""

from math import ceil, radians

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from backend.app.tools.cell import frames, profile
from backend.app.tools.robotics.frames import transform_points
from backend.app.tools.robotics.reach import (
    TCP, arm_indices, home_configuration, reachable_pose, solve_pose,
)
from backend.app.tools.robotics.trajectory import Trajectory


def joint_indices(model):
    roles = ("driver", "spring_link", "follower", "coupler")
    return [[model.joint(f"robot/gripper/{side}_{role}_joint").qposadr[0] for role in roles]
            for side in ("left", "right")]


def interpret(program, model, scenario, *, check=None, abort=None):
    data = mujoco.MjData(model)
    qpos = home_configuration(model)
    finger_joints = joint_indices(model)
    arm = arm_indices(model)
    resolution = profile()
    relative = frames()[scenario.pose.parent].compose(scenario.pose)
    piece_xyz, piece_rot = np.asarray(relative.xyz_mm), relative.rotation
    targets = transform_points(program, scenario, model)
    seat = frames()["seat"]
    attach_offset = None
    attach_rotation = None
    result = Trajectory(scenario.scenario_id)
    time = 0.0
    aperture = 85.0
    outcome = "tray"

    def update():
        data.qpos[:] = qpos
        data.mocap_pos[0] = piece_xyz / 1000
        quat = piece_rot.as_quat()
        data.mocap_quat[0] = [quat[3], *quat[:3]]
        mujoco.mj_forward(model, data)

    def tcp():
        site = data.site(TCP)
        return site.xpos.copy() * 1000, Rotation.from_matrix(site.xmat.reshape(3, 3).copy())

    def record(step, dt):
        nonlocal time, piece_xyz, piece_rot
        if abort and abort():
            raise ValueError("Simulation cancelled")
        update()
        if attach_offset is not None:
            position, rotation = tcp()
            piece_xyz = position + rotation.apply(attach_offset)
            piece_rot = rotation * attach_rotation
            update()
        time += dt
        result.add(data, step, outcome, round(time, 6), piece_xyz, piece_rot, aperture)
        if check:
            diagnostic = check(data, result.steps[-1])
            if diagnostic:
                result.diagnostic = diagnostic
                raise ValueError(diagnostic.get("reason", "Trajectory validation failed"))

    move = None
    try:
        record("start", 0)
        for move in program.actions:
            if move.kind in ("open_gripper", "close_gripper"):
                if move.kind == "close_gripper":
                    width = program.part_size_mm[2 if scenario.orientation in ("left", "right") else 1]
                    if not 4 <= width <= 85:
                        raise ValueError(f"Grasp width {width:.2f} mm outside gripper aperture")
                    position, rotation = tcp()
                    goal, _ = targets["grasp"]
                    if np.linalg.norm(position - goal) > resolution.position_mm:
                        raise ValueError("Tool did not reach the grasp site")
                    attach_offset = rotation.inv().apply(piece_xyz - position)
                    attach_rotation = rotation.inv() * piece_rot
                    seat_rotation = seat.rotation * attach_rotation.inv()
                    seat_position = np.asarray(seat.xyz_mm) - seat_rotation.apply(attach_offset)
                    targets["seat"] = seat_position, seat_rotation
                    targets["seat_approach"] = seat_position + np.array([0, 0, 45]), seat_rotation
                    outcome = "attached"
                    aperture = width
                elif attach_offset is not None:
                    error_mm = np.linalg.norm(piece_xyz - seat.xyz_mm)
                    error_rad = (seat.rotation.inv() * piece_rot).magnitude()
                    if error_mm > resolution.position_mm or error_rad > radians(resolution.angle_deg):
                        raise ValueError("Part did not reach the fixture seat")
                    attach_offset = attach_rotation = None
                    outcome = "seated"
                    aperture = 85.0
                else:
                    aperture = 85.0
                angle = (85 - aperture) / 85 * .72
                for indices in finger_joints:
                    qpos[indices] = [angle, angle, -angle, -angle]
                record(move.id, .2)
                continue
            position, orientation = targets[move.target]
            if move.kind == "move_joint":
                start = qpos.copy()
                end = (home_configuration(model) if move.target == "safe"
                       else reachable_pose(model, position, orientation, qpos))
                delta = end[arm] - start[arm]
                count = max(1, ceil(np.max(abs(delta)) / radians(.8)))
                duration = max(.08, np.max(abs(delta)) / move.speed_rad_s)
                for k in range(1, count + 1):
                    qpos[arm] = start[arm] + delta * (k / count)
                    record(move.id, duration / count)
            else:
                start, original = tcp()
                distance = np.linalg.norm(position - start)
                angle = (original.inv() * orientation).magnitude()
                count = max(1, ceil(distance / 3), ceil(angle / radians(2)))
                rotations = Slerp([0, 1], Rotation.concatenate([original, orientation]))
                for k in range(1, count + 1):
                    fraction = k / count
                    solved = solve_pose(model, start + (position - start) * fraction,
                                        rotations(fraction), qpos, precise=True)
                    if np.max(abs(solved[arm] - qpos[arm])) > radians(12):
                        raise ValueError("Linear motion has a discontinuous IK branch")
                    qpos[arm] = solved[arm]
                    record(move.id, max(.02, distance / move.speed_mm_s / count))
    except ValueError as error:
        result.status = "failed"
        if result.diagnostic is None:
            result.diagnostic = {"reason": str(error), "step": move.id if move else "start", "time": time}
    return result
