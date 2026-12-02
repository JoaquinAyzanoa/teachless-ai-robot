"""Execute the same neutral program against an explicit part pose."""

from math import ceil, radians

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from backend.app.tools.cell import frames, profile
from backend.app.tools.robotics.clearance import Clearance
from backend.app.tools.robotics.frames import transform_points
from backend.app.tools.robotics.joint_path import interpolate, path_between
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

    def set_aperture(width):
        direction = data.site(TCP).xmat.reshape(3, 3)[:, 1].copy()
        lo, hi = 0.0, .8
        for _ in range(18):
            angle = (lo + hi) / 2
            for indices in finger_joints:
                qpos[indices] = [angle, angle, -angle, -angle]
            update()
            delta = data.geom("robot/gripper/right_pad1").xpos - data.geom("robot/gripper/left_pad1").xpos
            gap = abs(delta @ direction) * 1000 - 8
            if gap > width:
                lo = angle
            else:
                hi = angle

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

    def linear_to(position, orientation, step, speed=80):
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
            record(step, max(.02, distance / speed / count))

    def planned_joint(motion, position, orientation):
        plan_data = mujoco.MjData(model)
        scan = Clearance(model, resolution.clearance_mm + .25)
        limits = {int(model.jnt_qposadr[i]): model.jnt_range[i]
                  for i in range(model.njnt) if model.jnt_limited[i]}

        def valid(positions):
            if abort and abort():
                return False
            if any(not (limits[i][0] <= value <= limits[i][1])
                   for i, value in zip(arm, positions) if i in limits):
                return False
            plan_data.qpos[:] = qpos
            plan_data.qpos[arm] = positions
            plan_data.mocap_pos[0] = piece_xyz / 1000
            pq = piece_rot.as_quat()
            plan_data.mocap_quat[0] = [pq[3], *pq[:3]]
            mujoco.mj_forward(model, plan_data)
            if attach_offset is not None:
                tcp_plan = plan_data.site(TCP)
                rotate = Rotation.from_matrix(tcp_plan.xmat.reshape(3, 3))
                plan_data.mocap_pos[0] = tcp_plan.xpos + rotate.apply(attach_offset) / 1000
                pq = (rotate * attach_rotation).as_quat()
                plan_data.mocap_quat[0] = [pq[3], *pq[:3]]
                mujoco.mj_forward(model, plan_data)
            return scan(plan_data, {"step": motion.id, "mode": outcome, "t": time}) is None

        start = qpos[arm].copy()
        goals = []
        if motion.target == "safe":
            goals = [home_configuration(model)[arm]]
        else:
            seeds = [start, [0, -1.7, -1.6, -1.7, -1.55, 0],
                     [0, -1.7, -1.6, -1.7, 1.55, 0],
                     [2.5, -1.2, 1.8, -1.7, -1.55, 0],
                     [-1.57, -1.57, 1.57, -1.57, -1.57, 0]]
            for seed in seeds:
                test = qpos.copy()
                test[arm] = seed
                try:
                    final = solve_pose(model, position, orientation, test, precise=True)[arm]
                except ValueError:
                    continue
                if all(np.linalg.norm(previous - final) > .05 for previous in goals):
                    goals.append(final)
            goals.sort(key=lambda item: np.linalg.norm(item - start))
        for goal in goals:
            if motion.id == "transfer" and scenario.orientation == "right":
                seat_seed = qpos.copy()
                seat_seed[arm] = goal
                try:
                    seated_q = solve_pose(model, *targets["seat"], seat_seed, precise=True)
                except ValueError:
                    continue
                plan_data.mocap_pos[0] = np.asarray(seat.xyz_mm) / 1000
                quat = seat.xyzw
                plan_data.mocap_quat[0] = [quat[3], *quat[:3]]
                can_release = True
                for fraction in np.linspace(1, .01, 12):
                    plan_data.qpos[:] = seated_q
                    for indices in finger_joints:
                        plan_data.qpos[indices] = seated_q[indices] * fraction
                    mujoco.mj_forward(model, plan_data)
                    if scan(plan_data, {"step": "release", "mode": "seated", "t": time}):
                        can_release = False
                        break
                if not can_release:
                    continue
            path = path_between(start, goal, valid)
            if path:
                for waypoint in path:
                    previous = qpos[arm].copy()
                    count = interpolate(previous, waypoint, radians(.8))
                    duration = max(.08, np.max(abs(waypoint - previous)) / motion.speed_rad_s)
                    for step in count:
                        qpos[arm] = step
                        record(motion.id, duration / len(count))
                return
        raise ValueError(f"No clearance-checked path for {motion.id}")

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
                    retract = (-seat_rotation.apply([0, 0, 1]) * 105
                               if program.transfer_height_mm else np.array([0, 0, 45]))
                    targets["seat_approach"] = seat_position + retract, seat_rotation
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
                set_aperture(aperture)
                record(move.id, .2)
                continue
            position, orientation = targets[move.target]
            if move.id == "transfer" and attach_offset is not None and program.transfer_height_mm:
                start, source_rotation = tcp()
                level = max(program.transfer_height_mm, start[2], position[2] + 30)
                raised = np.array([start[0], start[1], level])
                linear_to(raised, source_rotation, move.id)
            if move.kind == "move_joint" and program.transfer_height_mm and move.id in {"transfer", "return"}:
                planned_joint(move, position, orientation)
            elif move.kind == "move_joint":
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
                linear_to(position, orientation, move.id, move.speed_mm_s)
    except ValueError as error:
        result.status = "failed"
        if result.diagnostic is None:
            result.diagnostic = {"reason": str(error), "step": move.id if move else "start", "time": time}
    return result
