"""Kinematic target validation for the local reference cell."""

import math

import mink
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from backend.app.tools.cell import profile, robot_policy

TCP = "robot/gripper/pinch"
ARM_NAMES = (
    "shoulder_pan_joint", "shoulder_lift_joint", "elbow_joint",
    "wrist_1_joint", "wrist_2_joint", "wrist_3_joint",
)


def arm_indices(model):
    return [model.joint(f"robot/{name}").qposadr[0] for name in ARM_NAMES]


def nearest_arm_angles(model, goal, start):
    """Choose equivalent revolute angles near the current posture within joint limits."""
    limits = np.array([model.joint(f"robot/{name}").range for name in ARM_NAMES])
    period = 2 * np.pi
    turns = np.clip(np.round((start - goal) / period),
                    np.ceil((limits[:, 0] - goal) / period),
                    np.floor((limits[:, 1] - goal) / period))
    return goal + period * turns


def home_configuration(model):
    data = mujoco.MjData(model)
    key = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_KEY, "robot/home")
    if key >= 0:
        mujoco.mj_resetDataKeyframe(model, data, key)
    else:
        data.qpos[arm_indices(model)] = [-1.57, -1.57, 1.57, -1.57, -1.57, 0]
    mujoco.mj_forward(model, data)
    return data.qpos.copy()


def tcp_pose(model, qpos):
    data = mujoco.MjData(model)
    data.qpos[:] = qpos
    mujoco.mj_forward(model, data)
    site = data.site(TCP)
    return site.xpos.copy() * 1000, Rotation.from_matrix(site.xmat.reshape(3, 3).copy())


def inside_workspace(xyz_mm, policy):
    return (
        np.isfinite(xyz_mm).all()
        and policy.workspace_z_mm[0] <= xyz_mm[2] <= policy.workspace_z_mm[1]
        and np.linalg.norm(xyz_mm) <= policy.workspace_radius_mm
    )


def solve_pose(model, xyz_mm, rotation, seed, *, max_steps=145, precise=False):
    if not inside_workspace(xyz_mm, robot_policy()):
        raise ValueError("Point outside cell workspace")
    configuration = mink.Configuration(model, q=seed)
    task = mink.FrameTask(TCP, "site", position_cost=1.0, orientation_cost=0.25, lm_damping=1e-4)
    q = rotation.as_quat()
    transform = mink.SE3.from_rotation_and_translation(
        mink.SO3(wxyz=np.asarray([q[3], *q[:3]])), np.asarray(xyz_mm) / 1000,
    )
    task.set_target(transform)
    output = profile()
    precision = 0.1 if precise else 1.0
    for _ in range(max_steps):
        error = task.compute_error(configuration)
        if np.linalg.norm(error[:3]) * 1000 <= output.position_mm * precision and (
            np.linalg.norm(error[3:]) <= math.radians(output.angle_deg * precision)
        ):
            return configuration.q.copy()
        try:
            velocity = mink.solve_ik(configuration, [task], .04, "quadprog", damping=5e-5)
        except (ValueError, RuntimeError) as error:
            raise ValueError("No feasible inverse-kinematics solution") from error
        configuration.integrate_inplace(velocity, .04)
    raise ValueError("TCP pose did not converge within tolerance")


def reachable_pose(model, xyz_mm, rotation, seed):
    indices = arm_indices(model)
    alternative = seed.copy()
    alternative[indices] = [0, -1.7, -1.6, -1.7, -1.55, 0]
    flipped = alternative.copy()
    flipped[indices[4]] = 1.55
    for candidate in (seed, alternative, flipped):
        try:
            return solve_pose(model, xyz_mm, rotation, candidate)
        except ValueError as error:
            last_error = error
    raise last_error
