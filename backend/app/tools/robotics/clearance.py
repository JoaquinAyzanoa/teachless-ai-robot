"""Signed distances between collision geometries of the synthetic cell."""

from itertools import combinations

import mujoco
import numpy as np

from backend.app.tools.cell import robot_policy


def signed_distance_mm(model, data, a, b, max_mm=30):
    segment = np.zeros(6)
    value = mujoco.mj_geomDistance(model, data, a, b, max_mm / 1000, segment)
    return float(value * 1000), (segment * 1000).tolist()


def collision_pairs(model):
    items = []
    for index in range(model.ngeom):
        if not int(model.geom_contype[index]):
            continue
        name = model.geom(index).name
        body = model.body(int(model.geom_bodyid[index])).name
        category = "part" if body == "piece" else "environment" if body == "world" else (
            "gripper" if body.startswith("robot/gripper/") else "arm"
        )
        items.append((index, name or body, body, category))
    arm_order = {
        f"robot/{name}": index
        for index, name in enumerate(("base", "shoulder_link", "upper_arm_link",
                                      "forearm_link", "wrist_1_link", "wrist_2_link", "wrist_3_link"))
    }
    pairs = []
    for first, second in combinations(items, 2):
        a, b = first[-1], second[-1]
        if a == b and a in ("gripper", "part", "environment"):
            continue
        if a == b == "arm" and abs(arm_order[first[2]] - arm_order[second[2]]) <= 1:
            continue
        if {a, b} == {"arm", "gripper"}:
            arm = first if a == "arm" else second
            if arm_order[arm[2]] >= 5:
                continue
        pairs.append((first, second))
    return pairs


def contact_pair(first, second, step):
    names = {first[1], second[1]}
    categories = {first[-1], second[-1]}
    if categories == {"part", "environment"}:
        if "tray" in names and step["mode"] == "tray":
            return True
        if "tray" in names and step["step"] in ("close", "lift"):
            return True
        if ("receiving_tray" in names or any(name.startswith("fixture_") for name in names)) and (
            step["mode"] == "seated" or step["step"] == "lower-seat"
        ):
            return True
    if categories == {"part", "gripper"} and any("_pad" in n for n in names):
        return step["mode"] == "attached" or step["step"] in ("lower", "close", "release", "withdraw")
    return False


class Clearance:
    def __init__(self, model, required_mm, *, include_part=True):
        self.model = model
        self.policy = robot_policy()
        self.required_mm = required_mm
        self.pairs = collision_pairs(model)
        if not include_part:
            self.pairs = [(a, b) for a, b in self.pairs if "part" not in (a[-1], b[-1])]
        self.first = np.asarray([a[0] for a, _ in self.pairs], dtype=int)
        self.second = np.asarray([b[0] for _, b in self.pairs], dtype=int)
        self.radii = model.geom_rbound[self.first] + model.geom_rbound[self.second]
        self.limits_by_phase = {}
        self.minimum = 30.0
        self.closest = None
        self.closest_time = None
        self.piece = [i for i in range(model.ngeom) if model.geom(i).name.startswith("piece_")]
        self.pads = [
            [model.geom(f"robot/gripper/{side}_pad{number}").id for number in (1, 2)]
            for side in ("left", "right")
        ] if mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, "robot/gripper/left_pad1") >= 0 else []

    def measure(self, data, step, *, track=True, limits=None):
        bound = np.linalg.norm(data.geom_xpos[self.first] - data.geom_xpos[self.second], axis=1)
        close = np.flatnonzero(bound - self.radii <= .03)
        gaps = np.full(len(self.pairs), 30.0)
        if limits is None:
            phase = (step["step"], step["mode"])
            if phase not in self.limits_by_phase:
                self.limits_by_phase[phase] = np.array([
                    -self.policy.max_contact_penetration_mm if contact_pair(first, second, step)
                    else self.required_mm for first, second in self.pairs
                ])
            limits = self.limits_by_phase[phase]
        for index in close:
            first, second = self.pairs[index]
            i, j = first[0], second[0]
            required_mm = limits[index]
            distance, segment = signed_distance_mm(self.model, data, i, j)
            gaps[index] = distance
            if track and required_mm >= 0 and distance < self.minimum:
                self.minimum = distance
                self.closest = (first[1], second[1])
                self.closest_time = step["t"]
            if distance < required_mm - 1e-5:
                return gaps, limits, {
                    "reason": "collision" if distance < 0 else "insufficient clearance",
                    "step": step["step"], "time": step["t"], "distance_mm": distance,
                    "required_mm": required_mm, "geometries": [first[1], second[1]],
                    "geom_ids": [i, j], "segment_mm": segment,
                }
        return gaps, limits, None

    def __call__(self, data, step):
        return self.measure(data, step)[2]

    def support_contact(self, data, step, supports):
        for support in supports:
            geom_id = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, support)
            if geom_id < 0:
                continue
            gap = min((signed_distance_mm(self.model, data, geom_id, part)[0]
                       for part in self.piece), default=30)
            if gap > self.policy.max_support_gap_mm:
                return {"reason": "support contact missing", "step": step["step"],
                        "time": step["t"], "geometries": [support, "piece"], "distance_mm": gap,
                        "required_mm": self.policy.max_support_gap_mm}
        return None

    def grasp_contact(self, data, step):
        for gap in self.grasp_gaps_mm(data):
            if gap > self.policy.max_support_gap_mm:
                return {"reason": "grasp contact missing", "step": step["step"],
                        "time": step["t"], "distance_mm": gap}
        return None

    def grasp_gaps_mm(self, data):
        return tuple(min((signed_distance_mm(self.model, data, pad, part)[0]
                          for pad in side for part in self.piece), default=30.0) for side in self.pads)
