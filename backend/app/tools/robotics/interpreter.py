"""Execute the same neutral program against an explicit part pose."""

from math import ceil, degrees, radians

from pydantic import TypeAdapter

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from backend.app.domain.program import Action
from backend.app.tools.cell import frames, gradual_grip_settings, profile, reference_program, robot_policy
from backend.app.tools.robotics.capability import footprint_check, tray_bounds
from backend.app.tools.robotics.centering import center_until_contact
from backend.app.tools.robotics.clearance import Clearance
from backend.app.tools.robotics.frames import placement_pose, rotated_bounds, seat_targets, transform_points
from backend.app.tools.robotics.gripper import close_until_contact, contacts_reached, joint_indices, set_aperture
from backend.app.tools.robotics.joint_path import interpolate, path_between
from backend.app.tools.robotics.motion_checks import MotionChecks
from backend.app.tools.robotics.reach import (
    TCP, arm_indices, home_configuration, nearest_arm_angles, reachable_pose, solve_pose,
)
from backend.app.tools.robotics.trajectory import Trajectory


def interpret(program, model, scenario, *, check=None, abort=None, grasp=None, require_grasp=False):
    data = mujoco.MjData(model)
    qpos = home_configuration(model)
    finger_joints = joint_indices(model)
    arm = arm_indices(model)
    resolution = profile()
    policy = robot_policy()
    fixed_pickup = program.scenario_input == "fixed-pickup"
    contact_sensor = Clearance(model, resolution.clearance_mm) if program.gripper_control else None
    reference = check is None
    along_tool_axis = bool(program.transfer_height_mm or (
        reference and scenario.orientation in {"left", "right"}
    ))
    cell_frames = frames(program.cell_version)
    relative = cell_frames[scenario.pose.parent].compose(scenario.pose)
    piece_xyz, piece_rot = np.asarray(relative.xyz_mm), relative.rotation
    targets = transform_points(program, scenario, model, cell_frames=cell_frames, grasp=grasp)
    seat = placement_pose(program, relative, cell_frames)
    attach_offset = None
    attach_rotation = None
    result = Trajectory(scenario.scenario_id)
    time = 0.0
    aperture = policy.gripper_aperture_mm[1]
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

    def record_closing(xyz, rotation, width, dt):
        nonlocal piece_xyz, piece_rot, aperture
        piece_xyz, piece_rot, aperture = xyz, rotation, width
        record("close", dt)

    def planned_joint(motion, position, orientation):
        plan_data = mujoco.MjData(model)
        scan = Clearance(model, resolution.clearance_mm + .25, include_part=not fixed_pickup)
        checks = MotionChecks(model, policy)
        ceiling = (
            max(tcp()[0][2], position[2]) + policy.empty_travel_headroom_mm
            if motion.id in {"approach", "return"} else policy.workspace_z_mm[1]
        )

        def valid(positions):
            if abort and abort():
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
            if plan_data.site(TCP).xpos[2] * 1000 > ceiling:
                return False
            sample = {"step": motion.id, "mode": outcome, "t": time}
            return not (checks.check(plan_data, sample) or scan(plan_data, sample))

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
                for equivalent in (nearest_arm_angles(model, final, start), final):
                    if all(np.linalg.norm(previous - equivalent) > .05 for previous in goals):
                        goals.append(equivalent)
            goals.sort(key=lambda item: np.linalg.norm(item - start))
        planned_release_failure = None
        release_reachable = False
        for goal in goals:
            if not fixed_pickup and motion.id == "transfer" and scenario.orientation == "right":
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
                    failure = scan(plan_data, {"step": "release", "mode": "seated", "t": time})
                    if failure:
                        planned_release_failure = planned_release_failure or failure
                        can_release = False
                        break
                if not can_release:
                    continue
                release_reachable = True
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
        if planned_release_failure and not release_reachable:
            result.diagnostic = planned_release_failure
            raise ValueError(planned_release_failure["reason"])
        raise ValueError(f"No clearance-checked path for {motion.id}")

    move = None
    try:
        expected = TypeAdapter(tuple[Action, ...]).validate_python(reference_program()["actions"])
        if program.actions != expected:
            raise ValueError("Program changes the approved movement or signal sequence")
        record("start", 0)
        if require_grasp and grasp is None:
            raise ValueError("no compatible grasp")
        for move in program.actions:
            if move.kind in ("open_gripper", "close_gripper"):
                if move.kind == "close_gripper":
                    width = grasp.width_mm if grasp is not None else program.part_size_mm[
                        2 if scenario.orientation in ("left", "right") else 1
                    ]
                    if not fixed_pickup and not policy.gripper_aperture_mm[0] <= width <= policy.gripper_aperture_mm[1]:
                        raise ValueError(f"Grasp width {width:.2f} mm outside gripper aperture")
                    position, rotation = tcp()
                    goal, target_rotation = targets["grasp"]
                    error_mm = float(np.linalg.norm(position - goal))
                    error_rad = (target_rotation.inv() * rotation).magnitude()
                    result.pose_errors["grasp"] = {"position_mm": error_mm, "angle_deg": degrees(error_rad)}
                    if error_mm > resolution.position_mm or error_rad > radians(resolution.angle_deg):
                        raise ValueError("Tool did not reach the grasp site")
                    aperture = width
                elif attach_offset is not None:
                    if fixed_pickup:
                        position, rotation = tcp()
                        goal, target_rotation = targets["seat"]
                        error_mm = float(np.linalg.norm(position - goal))
                        error_rad = (target_rotation.inv() * rotation).magnitude()
                        placed = seat.model_copy(update={
                            "xyz_mm": tuple(piece_xyz), "xyzw": tuple(piece_rot.as_quat()),
                        })
                        footprint = footprint_check(
                            scenario.scenario_id, "seat", "receiving_footprint", placed,
                            program.part_size_mm, tray_bounds(program.cell_version)["receiving_tray"],
                        )
                        if not footprint.passed:
                            raise ValueError("part overhangs receiving tray")
                    else:
                        error_mm = float(np.linalg.norm(piece_xyz - seat.xyz_mm))
                        error_rad = (seat.rotation.inv() * piece_rot).magnitude()
                    result.pose_errors["seat"] = {"position_mm": error_mm, "angle_deg": degrees(error_rad)}
                    if error_mm > resolution.position_mm or error_rad > radians(resolution.angle_deg):
                        raise ValueError("Part did not reach the fixture seat")
                    attach_offset = attach_rotation = None
                    outcome = "seated"
                    aperture = policy.gripper_aperture_mm[1]
                else:
                    aperture = policy.gripper_aperture_mm[1]
                if move.kind == "close_gripper" and fixed_pickup:
                    initial_tilt = degrees(piece_rot.magnitude())
                    settings = program.grip_settings
                    if settings is None and program.grip_profile == "gradual":
                        settings = gradual_grip_settings(program.cell_version)
                    center_until_contact(model, data, qpos, finger_joints, piece_xyz, piece_rot,
                                         policy, update, record_closing, abort, settings=settings)
                    result.pad_gaps_mm = contact_sensor.grasp_gaps_mm(data)
                    if max(result.pad_gaps_mm) > policy.max_support_gap_mm:
                        raise ValueError("grasp contact missing")
                    low, high = rotated_bounds(piece_rot, program.part_size_mm)
                    offset = float(piece_xyz[1] + (low[1] + high[1]) / 2 - position[1])
                    residual = degrees(piece_rot.magnitude())
                    result.centering = {
                        "initial_angle_deg": initial_tilt, "residual_angle_deg": residual,
                        "lateral_offset_mm": offset,
                    }
                    if check and (residual > resolution.angle_deg or abs(offset) > resolution.position_mm):
                        raise ValueError("part did not center")
                    actual_aperture = aperture
                elif move.kind == "close_gripper" and contact_sensor is not None:
                    aperture, result.pad_gaps_mm = close_until_contact(
                        data, qpos, finger_joints, policy, update, contact_sensor.grasp_gaps_mm, abort,
                    )
                    actual_aperture = aperture
                else:
                    actual_aperture = set_aperture(data, qpos, finger_joints, aperture, update)
                result.apertures_mm[move.id] = actual_aperture
                if abs(aperture - actual_aperture) > policy.max_support_gap_mm:
                    raise ValueError("Gripper did not reach the commanded aperture")
                if move.kind == "close_gripper":
                    if grasp is not None:
                        world_points = [relative.apply(point) for point in grasp.contact_points_mm]
                        if not contacts_reached(model, data, world_points, policy.max_support_gap_mm):
                            raise ValueError("grasp contact missing")
                    attach_offset = rotation.inv().apply(piece_xyz - position)
                    attach_rotation = rotation.inv() * piece_rot
                    result.grasp_transform = {
                        "parent": "tcp", "child": "part", "xyz_mm": attach_offset.tolist(),
                        "xyzw": attach_rotation.as_quat().tolist(),
                    }
                    if not fixed_pickup:
                        targets.update(seat_targets(
                            seat, attach_offset, attach_rotation, along_tool_axis, policy,
                        ))
                    outcome = "attached"
                record(move.id, .2)
                continue
            position, orientation = targets[move.target]
            if move.id == "transfer" and attach_offset is not None and program.transfer_height_mm:
                start, source_rotation = tcp()
                level = max(program.transfer_height_mm, start[2], position[2] + policy.transfer_overhead_mm)
                raised = np.array([start[0], start[1], level])
                linear_to(raised, source_rotation, move.id)
            if move.kind == "move_joint" and (move.id in {"approach", "return"}
                    or ((fixed_pickup or reference or program.transfer_height_mm) and move.id == "transfer")):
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
        if (outcome != "seated" or aperture != policy.gripper_aperture_mm[1]
                or not np.allclose(qpos[arm], home_configuration(model)[arm], rtol=0, atol=1e-8)):
            raise ValueError("Program did not seat and release the part and return home")
    except ValueError as error:
        result.status = "failed"
        if result.diagnostic is None:
            result.diagnostic = {"reason": str(error), "step": move.id if move else "start", "time": time}
    return result
