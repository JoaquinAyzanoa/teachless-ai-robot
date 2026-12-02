"""Simulate a free part between the moving jaw pads during closure."""

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from backend.app.domain.simulation import GripSettings
from backend.app.tools.robotics.gripper import aperture_mm, set_aperture

CONTACT_FORCE_N = 1.0
CONTACT_HOLD_S = .1
CLOSE_TIMEOUT_S = 3.0


def contact_model(model, data, piece_xyz, piece_rot):
    # The arm is stationary during closure. Copy its pad and tray geometry into
    # a contact model so the part can move freely while the jaws close.
    spec = mujoco.MjSpec()
    spec.option.timestep = .002
    spec.option.integrator = mujoco.mjtIntegrator.mjINT_IMPLICITFAST
    spec.option.cone = mujoco.mjtCone.mjCONE_ELLIPTIC
    tray = model.geom("tray")
    spec.worldbody.add_geom(name="tray", type=tray.type[0], pos=data.geom_xpos[tray.id],
                            size=tray.size, friction=[.18, .005, .0001])
    piece = model.geom("piece_body")
    quat = piece_rot.as_quat()
    body = spec.worldbody.add_body(name="part", pos=piece_xyz / 1000, quat=[quat[3], *quat[:3]])
    body.add_freejoint()
    body.add_geom(name="part", type=piece.type[0], pos=piece.pos, size=piece.size, density=1000,
                  friction=[.18, .005, .0001])
    pads = []
    for side in ("left", "right"):
        for number in (1, 2):
            pad = model.geom(f"robot/gripper/{side}_pad{number}")
            pads.append(pad.id)
            jaw = spec.worldbody.add_body(name=f"{side}{number}", mocap=True)
            jaw.add_geom(name=jaw.name, type=pad.type[0], size=pad.size,
                         friction=pad.friction, solref=pad.solref, solimp=pad.solimp,
                         priority=int(pad.priority[0]))
    return spec.compile(), pads


def center_until_contact(model, data, qpos, fingers, piece_xyz, piece_rot, policy, update, sample, abort,
                         *, settings: GripSettings | None = None):
    physics, pads = contact_model(model, data, piece_xyz, piece_rot)
    state = mujoco.MjData(physics)
    part = physics.geom("part").id
    side_by_geom = {physics.geom(name).id: index // 2
                    for index, name in enumerate(("left1", "left2", "right1", "right2"))}
    start = qpos.copy()
    set_aperture(data, qpos, fingers, policy.gripper_aperture_mm[0], update)
    travel = qpos - start
    force = np.zeros(6)
    fraction = 0.0
    stable_steps = 0
    last_sample = 0
    dt = physics.opt.timestep
    # Give the part time to settle under bilateral contact before lifting it.
    hold_ticks = round((settings.contact_hold_s if settings else CONTACT_HOLD_S) / dt)
    close_timeout = settings.timeout_s if settings else CLOSE_TIMEOUT_S
    increment = settings.stroke_per_second * dt if settings else .0015
    for tick in range(1, round(close_timeout / dt) + 1):
        if abort and abort():
            raise ValueError("Simulation cancelled")
        qpos[:] = start + travel * fraction
        update()
        state.mocap_pos[:] = data.geom_xpos[pads]
        quats = Rotation.from_matrix(data.geom_xmat[pads].reshape(-1, 3, 3)).as_quat()
        state.mocap_quat[:] = quats[:, [3, 0, 1, 2]]
        mujoco.mj_step(physics, state)
        normal_forces = [0.0, 0.0]
        for index, contact in enumerate(state.contact):
            first, second = contact.geom
            other = second if first == part else first if second == part else None
            side = side_by_geom.get(other)
            if side is not None:
                mujoco.mj_contactForce(physics, state, index, force)
                normal_forces[side] += force[0]
        bilateral = min(normal_forces) >= CONTACT_FORCE_N
        stable_steps = stable_steps + 1 if bilateral else 0
        if tick % 5 == 0 or stable_steps >= hold_ticks:
            xyz = state.qpos[:3] * 1000
            w, x, y, z = state.qpos[3:7]
            sample(xyz, Rotation.from_quat([x, y, z, w]), aperture_mm(data), dt * (tick - last_sample))
            last_sample = tick
        if stable_steps >= hold_ticks:
            return
        if not bilateral:
            fraction = min(1., fraction + increment)
    raise ValueError("grasp contact missing")
