"""Simulate and inspect one scenario against the demo profile."""

import hashlib
import json
from copy import deepcopy

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from backend.app.tools.cell import profile, robot_policy
from backend.app.tools.robotics.clearance import Clearance
from backend.app.tools.robotics.frames import fit_support
from backend.app.tools.robotics.grasp_binding import grasps_for_pose
from backend.app.tools.robotics.interpreter import interpret
from backend.app.tools.robotics.motion_checks import MotionChecks


class IntervalClearance:
    def __init__(self, model):
        self.model = model
        self.profile = profile()
        self.clearance = Clearance(model, self.profile.clearance_mm)
        tray = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "receiving_tray")
        self.destination_supports = ("receiving_tray",) if tray >= 0 else ("fixture_left", "fixture_right")
        self.motion = MotionChecks(model, robot_policy())
        self.last = None
        self.scratch = mujoco.MjData(model)
        self.previous = mujoco.MjData(model)
        self.max_motion_mm = 0.0
        self.samples = 0

    def _inspect(self, data, step, *, track=True, limits=None):
        self.samples += 1
        gaps, limits, failure = self.clearance.measure(data, step, track=track, limits=limits)
        failure = failure or self.motion.check(data, step)
        return gaps, limits, self.motion.workspace_margin(data), failure

    def __call__(self, data, step):
        endpoint = self._inspect(data, step)
        if endpoint[-1]:
            return endpoint[-1]
        if self.last is not None:
            failure = self._sweep(self.last, step, endpoint)
            if failure:
                return failure
        self.last = deepcopy(step)
        self.last_check = endpoint
        mujoco.mj_copyData(self.previous, self.model, data)
        if step["step"] == "close" and step["mode"] == "attached":
            return self.clearance.grasp_contact(data, step)
        if step["step"] in {"start", "release"}:
            supports = ("tray",) if step["step"] == "start" else self.destination_supports
            return self.clearance.support_contact(data, step, supports)
        return None

    def _sweep(self, old, step, endpoint):
        start_q, finish_q = np.asarray(old["qpos"]), np.asarray(step["qpos"])
        start_p, finish_p = np.asarray(old["piece_mm"]), np.asarray(step["piece_mm"])
        rotate = Slerp([0, 1], Rotation.from_quat([old["piece_xyzw"], step["piece_xyzw"]]))
        attached = old["mode"] == step["mode"] == "attached"
        offset = None
        if attached:
            old_tcp = Rotation.from_quat(old["tcp_xyzw"])
            offset = old_tcp.inv().apply(start_p - np.asarray(old["tcp_mm"]))
            local = old_tcp.inv() * Rotation.from_quat(old["piece_xyzw"])
        qdelta = np.abs(finish_q - start_q)
        motion = self.motion.distances(
            qdelta, offset=offset, part_distance_mm=np.linalg.norm(finish_p - start_p),
            part_angle=(rotate(0).inv() * rotate(1)).magnitude(),
        )
        largest = float(max(motion[np.r_[self.clearance.first, self.clearance.second]], default=0.0))
        pair_motion = motion[self.clearance.first] + motion[self.clearance.second]
        joint_deg = np.degrees(max(qdelta, default=0))
        tcp_motion = self.motion.tcp_bounds @ qdelta * 1000 if self.motion.tcp_bounds is not None else 0
        if (np.linalg.norm(finish_p - start_p) > 100 * self.profile.sample_mm
                or joint_deg > 100 * self.profile.sample_joint_deg):
            return self._inconclusive(step)

        # A phase transition permits only those contacts listed for either endpoint
        # while it is breaking or establishing contact at that endpoint.
        phase_transition = old["step"] != step["step"] or old["mode"] != step["mode"]
        left = self._inspect(self.previous, old, track=False) if phase_transition else self.last_check
        limits = np.minimum(left[1], endpoint[1]) if phase_transition else endpoint[1]
        remaining = 512

        def verify(a, b, first, last):
            nonlocal remaining
            span = b - a
            if (largest * span <= self.profile.sample_mm
                    and joint_deg * span <= self.profile.sample_joint_deg
                    and min(first[2], last[2]) >= tcp_motion * span / 2
                    and np.all(np.minimum(first[0], last[0]) - pair_motion * span / 2 >= limits - 1e-5)):
                self.max_motion_mm = max(self.max_motion_mm, largest * span)
                return None
            if remaining == 0 or span < 1 / 16384:
                return self._inconclusive(step)
            remaining -= 1
            fraction = (a + b) / 2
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
            sampled = dict(step, t=old["t"] + (step["t"] - old["t"]) * fraction)
            center = self._inspect(self.scratch, sampled, limits=limits)
            failure = center[-1]
            return failure or verify(a, fraction, first, center) or verify(fraction, b, center, last)

        return verify(0, 1, left, endpoint)

    @staticmethod
    def _inconclusive(step):
        return {"reason": "sampling budget exhausted", "step": step["step"],
                "time": step["t"], "status": "inconclusive"}


def run_scenario(program, model, scenario, *, abort=None):
    fitted = fit_support(scenario, program.part_size_mm)
    automatic = program.grasp_supports is not None and program.scenario_input != "fixed-pickup"
    pairs = grasps_for_pose(program.grasp_supports, fitted.pose.rotation) if automatic else ()
    best = None
    best_rank = None
    action_order = {move.id: index for index, move in enumerate(program.actions)}
    for pair in pairs or (None,):
        check = IntervalClearance(model)
        result = interpret(program, model, fitted, check=check, abort=abort,
                           grasp=pair, require_grasp=automatic)
        if result.diagnostic and result.diagnostic.get("status") == "inconclusive":
            result.status = "inconclusive"
        if result.status == "passed":
            best = result, check, pair
            break
        diagnostic = result.diagnostic or {}
        rank = (result.status == "inconclusive", action_order.get(diagnostic.get("step"), -1))
        if best_rank is None or rank > best_rank:
            best, best_rank = (result, check, pair), rank
        if abort and abort():
            break
    result, check, pair = best
    return result, {
        "scenario_id": scenario.scenario_id, "status": result.status,
        "diagnostic": result.diagnostic, "minimum_mm": check.clearance.minimum,
        "samples": check.samples, "maximum_sample_motion_mm": check.max_motion_mm,
        "closest_geometries": check.clearance.closest, "closest_time": check.clearance.closest_time,
        "pose_errors": result.pose_errors, "apertures_mm": result.apertures_mm,
        "grasp_transform": result.grasp_transform,
        **({"centering": result.centering} if result.centering is not None else {}),
        **({"pad_gaps_mm": result.pad_gaps_mm} if result.pad_gaps_mm is not None else {}),
        **({"grasp": pair.model_dump(mode="json") if pair else None} if automatic else {}),
    }


def trace_digest(trajectory):
    payload = json.dumps(trajectory.steps, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()
