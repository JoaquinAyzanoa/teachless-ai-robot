"""Simulate and inspect one scenario against the demo profile."""

import hashlib
import json
from copy import deepcopy
from math import ceil

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from backend.app.tools.cell import profile
from backend.app.tools.robotics.clearance import Clearance
from backend.app.tools.robotics.frames import fit_support
from backend.app.tools.robotics.interpreter import interpret


class IntervalClearance:
    def __init__(self, model):
        self.model = model
        self.profile = profile()
        self.clearance = Clearance(model, self.profile.clearance_mm)
        self.last = None
        self.scratch = mujoco.MjData(model)
        self.max_motion_mm = 0.0
        self.samples = 0

    def __call__(self, data, step):
        snapshot = (deepcopy(step), data.geom_xpos.copy(), data.geom_xmat.copy())
        previous = self.last
        self.last = snapshot
        if previous is not None:
            old, positions, matrices = previous
            displacement = np.linalg.norm(data.geom_xpos - positions, axis=1)
            angles = (Rotation.from_matrix(matrices.reshape(-1, 3, 3)).inv()
                      * Rotation.from_matrix(data.geom_xmat.reshape(-1, 3, 3))).magnitude()
            movement = (displacement + self.model.geom_rbound * angles) * 1000
            radians = max(abs(np.asarray(step["qpos"]) - old["qpos"]), default=0)
            motion_mm = float(max(movement, default=0.0))
            subdivisions = max(1, ceil(motion_mm / self.profile.sample_mm),
                               ceil(np.degrees(radians) / self.profile.sample_joint_deg))
            if subdivisions > 100:
                return {"reason": "sampling budget exhausted", "step": step["step"],
                        "time": step["t"], "status": "inconclusive"}
            self.max_motion_mm = max(self.max_motion_mm, motion_mm / subdivisions)
            if subdivisions > 1:
                result = self._sweep(old, step, subdivisions)
                if result:
                    return result
        self.samples += 1
        failure = self.clearance(data, step)
        if failure is None and step["step"] == "close":
            failure = self.clearance.grasp_contact(data, step)
        return failure

    def _sweep(self, old, step, subdivisions):
        start_q, finish_q = np.asarray(old["qpos"]), np.asarray(step["qpos"])
        start_p, finish_p = np.asarray(old["piece_mm"]), np.asarray(step["piece_mm"])
        rotate = Slerp([0, 1], Rotation.from_quat([old["piece_xyzw"], step["piece_xyzw"]]))
        attached = old["mode"] == step["mode"] == "attached"
        if attached:
            old_tcp = Rotation.from_quat(old["tcp_xyzw"])
            offset = old_tcp.inv().apply(start_p - np.asarray(old["tcp_mm"]))
            local = old_tcp.inv() * Rotation.from_quat(old["piece_xyzw"])
        for index in range(1, subdivisions):
            fraction = index / subdivisions
            self.scratch.qpos[:] = start_q + (finish_q - start_q) * fraction
            self.scratch.mocap_pos[0] = (start_p + (finish_p - start_p) * fraction) / 1000
            q = rotate(fraction).as_quat()
            self.scratch.mocap_quat[0] = [q[3], *q[:3]]
            mujoco.mj_forward(self.model, self.scratch)
            if attached:
                tcp = self.scratch.site("robot/gripper/pinch")
                tcp_rotation = Rotation.from_matrix(tcp.xmat.reshape(3, 3))
                self.scratch.mocap_pos[0] = tcp.xpos + tcp_rotation.apply(offset) / 1000
                q = (tcp_rotation * local).as_quat()
                self.scratch.mocap_quat[0] = [q[3], *q[:3]]
                mujoco.mj_forward(self.model, self.scratch)
            self.samples += 1
            sampled = dict(step, t=old["t"] + (step["t"] - old["t"]) * fraction)
            if failure := self.clearance(self.scratch, sampled):
                return failure
        return None


def run_scenario(program, model, scenario, *, abort=None):
    check = IntervalClearance(model)
    result = interpret(program, model, fit_support(scenario, program.part_size_mm),
                       check=check, abort=abort)
    if result.diagnostic and result.diagnostic.get("status") == "inconclusive":
        result.status = "inconclusive"
    return result, {
        "scenario_id": scenario.scenario_id, "status": result.status,
        "diagnostic": result.diagnostic, "minimum_mm": check.clearance.minimum,
        "samples": check.samples, "maximum_sample_motion_mm": check.max_motion_mm,
    }


def trace_digest(trajectory):
    payload = json.dumps(trajectory.steps, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
