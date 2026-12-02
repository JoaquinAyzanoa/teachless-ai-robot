"""Geometry and actuation of the parallel-jaw gripper in the reference scene."""

import mujoco
import numpy as np

from backend.app.tools.robotics.reach import TCP, home_configuration

PAD_NAMES = tuple(f"robot/gripper/{side}_pad1" for side in ("left", "right"))


def joint_indices(model):
    roles = ("driver", "spring_link", "follower", "coupler")
    return [[model.joint(f"robot/gripper/{side}_{role}_joint").qposadr[0] for role in roles]
            for side in ("left", "right")]


def aperture_mm(data):
    direction = data.site(TCP).xmat.reshape(3, 3)[:, 1]
    left, right = (data.geom(name) for name in PAD_NAMES)
    return float(abs((right.xpos - left.xpos) @ direction) * 1000 - 8)


def set_aperture(data, qpos, finger_joints, width, update):
    lo, hi = 0.0, .8
    for _ in range(18):
        angle = (lo + hi) / 2
        for indices in finger_joints:
            qpos[indices] = [angle, angle, -angle, -angle]
        update()
        gap = aperture_mm(data)
        if gap > width:
            lo = angle
        else:
            hi = angle
    return gap


def close_until_contact(data, qpos, finger_joints, policy, update, contact_gaps, abort=None):
    """Stop at bilateral contact within the penetration limit of the simulated pads."""
    start = qpos.copy()
    set_aperture(data, qpos, finger_joints, policy.gripper_aperture_mm[0], update)
    travel = qpos - start

    def sample(fraction):
        if abort and abort():
            raise ValueError("Simulation cancelled")
        qpos[:] = start + travel * fraction
        update()
        return contact_gaps(data)

    previous = 0.0
    for fraction in np.linspace(0, 1, 161):
        gaps = sample(fraction)
        if max(gaps) <= 0:
            lo, hi = previous, fraction
            for _ in range(10):
                mid = (lo + hi) / 2
                if max(sample(mid)) <= 0:
                    hi = mid
                else:
                    lo = mid
            gaps = sample(hi)
            if min(gaps) >= -policy.max_contact_penetration_mm:
                return aperture_mm(data), gaps
            break
        if min(gaps) < -policy.max_contact_penetration_mm:
            break
        previous = fraction
    raise ValueError("grasp contact missing")


def pad_contact_height(model, width):
    """Distance from the TCP to a point just inside the lower pad in tool Z."""
    data = mujoco.MjData(model)
    qpos = home_configuration(model)

    def update():
        data.qpos[:] = qpos
        mujoco.mj_forward(model, data)

    update()
    set_aperture(data, qpos, joint_indices(model), width, update)
    tcp = data.site(TCP)
    pad = data.geom(PAD_NAMES[0])
    direction = tcp.xmat.reshape(3, 3)[:, 2]
    extent = np.abs(direction @ pad.xmat.reshape(3, 3)) @ model.geom_size[pad.id]
    return float(((pad.xpos - tcp.xpos) @ direction + extent) * 1000) - 2


def contacts_reached(model, data, world_points, tolerance_mm):
    tcp = data.site(TCP)
    direction = tcp.xmat.reshape(3, 3)[:, 1]
    points = sorted(world_points, key=lambda point: point @ direction)
    pads = sorted((data.geom(name) for name in PAD_NAMES), key=lambda pad: pad.xpos @ direction)
    for point, pad in zip(points, pads, strict=True):
        local = pad.xmat.reshape(3, 3).T @ (np.asarray(point) - pad.xpos * 1000)
        if np.any(np.abs(local) > model.geom_size[pad.id] * 1000 + tolerance_mm):
            return False
    return True
