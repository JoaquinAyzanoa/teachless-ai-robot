"""Bounds for rigid motion in the reference kinematic model."""

import mujoco
import numpy as np

from backend.app.tools.robotics.reach import TCP, inside_workspace


class MotionChecks:
    def __init__(self, model, policy):
        self.model, self.policy = model, policy
        self.tcp_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, TCP)
        self.limited = [
            (int(model.jnt_qposadr[i]), model.jnt_range[i]) for i in range(model.njnt)
            if model.jnt_limited[i]
        ]
        self.geom_bounds = np.array([
            self.coefficients(int(model.geom_bodyid[i]),
                              np.linalg.norm(model.geom_pos[i]) + model.geom_rbound[i])
            for i in range(model.ngeom)
        ])
        self.part_ids = [i for i in range(model.ngeom)
                         if model.body(int(model.geom_bodyid[i])).name == "piece"]
        self.tcp_body = int(model.site_bodyid[self.tcp_id]) if self.tcp_id >= 0 else 0
        self.tcp_radius = np.linalg.norm(model.site_pos[self.tcp_id]) if self.tcp_id >= 0 else 0.0
        self.tcp_bounds = self.coefficients(self.tcp_body, self.tcp_radius) if self.tcp_id >= 0 else None

    def coefficients(self, body, radius):
        """Bound each joint's motion by the radius of the affected rigid geometry."""
        coefficients = np.zeros(self.model.nq)
        while body:
            start = int(self.model.body_jntadr[body])
            for index in range(start, start + int(self.model.body_jntnum[body])):
                address = int(self.model.jnt_qposadr[index])
                if self.model.jnt_type[index] == mujoco.mjtJoint.mjJNT_HINGE:
                    coefficients[address] = radius + np.linalg.norm(self.model.jnt_pos[index])
                elif self.model.jnt_type[index] == mujoco.mjtJoint.mjJNT_SLIDE:
                    coefficients[address] = 1.0
            radius += np.linalg.norm(self.model.body_pos[body])
            body = int(self.model.body_parentid[body])
        return coefficients

    def check(self, data, step):
        reason = None
        if not np.isfinite(data.qpos).all():
            reason = "non-finite joint position"
        elif any(not (limits[0] - 1e-7 <= data.qpos[i] <= limits[1] + 1e-7) for i, limits in self.limited):
            reason = "joint limit exceeded"
        elif self.tcp_id >= 0 and not inside_workspace(data.site_xpos[self.tcp_id] * 1000, self.policy):
            reason = "point outside cell workspace"
        if reason:
            return {"reason": reason, "step": step["step"], "time": step["t"]}
        return None

    def distances(self, qdelta, *, offset=None, part_distance_mm=0.0, part_angle=0.0):
        motion = self.geom_bounds @ qdelta * 1000
        for index in self.part_ids:
            radius = np.linalg.norm(self.model.geom_pos[index]) + self.model.geom_rbound[index]
            if offset is None:
                motion[index] = part_distance_mm + radius * 1000 * part_angle
            else:
                full_radius = self.tcp_radius + np.linalg.norm(offset) / 1000 + radius
                motion[index] = self.coefficients(self.tcp_body, full_radius) @ qdelta * 1000
        return motion

    def workspace_margin(self, data):
        if self.tcp_id < 0:
            return float("inf")
        x = data.site_xpos[self.tcp_id] * 1000
        low, high = self.policy.workspace_z_mm
        return min(x[2] - low, high - x[2], self.policy.workspace_radius_mm - np.linalg.norm(x))
