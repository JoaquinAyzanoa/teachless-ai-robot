"""Trajectory data shared by the simulator and browser playback."""

from dataclasses import dataclass, field

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation


@dataclass
class Trajectory:
    scenario_id: str
    steps: list[dict] = field(default_factory=list)
    status: str = "passed"
    diagnostic: dict | None = None
    pose_errors: dict = field(default_factory=dict)
    apertures_mm: dict[str, float] = field(default_factory=dict)
    grasp_transform: dict | None = None
    pad_gaps_mm: tuple[float, float] | None = None
    centering: dict[str, float] | None = None

    def add(self, data, step, mode, time, piece_xyz, piece_rot, width):
        tcp = data.site("robot/gripper/pinch")
        self.steps.append({
            "t": time, "step": step, "mode": mode, "qpos": data.qpos.tolist(),
            "width_mm": width, "tcp_mm": (tcp.xpos * 1000).tolist(),
            "tcp_xyzw": Rotation.from_matrix(tcp.xmat.reshape(3, 3)).as_quat().tolist(),
            "piece_mm": list(piece_xyz), "piece_xyzw": piece_rot.as_quat().tolist(),
        })


def serialize_playback(model, trajectory: Trajectory, mesh=None):
    data = mujoco.MjData(model)
    visuals = []
    geometry = []
    for index in range(model.ngeom):
        geom = model.geom(index)
        name = geom.name
        if int(model.geom_group[index]) == 3 and not name.startswith("piece"):
            continue
        category = int(model.geom_type[index])
        item = {"id": index, "name": name or f"geom-{index}", "body_id": int(model.geom_bodyid[index]),
                "rgba": model.geom_rgba[index].tolist(), "size": model.geom_size[index].tolist()}
        if category == mujoco.mjtGeom.mjGEOM_MESH:
            mesh_id = int(model.geom_dataid[index])
            v, n = int(model.mesh_vertadr[mesh_id]), int(model.mesh_vertnum[mesh_id])
            f, m = int(model.mesh_faceadr[mesh_id]), int(model.mesh_facenum[mesh_id])
            item.update({"type": "mesh", "vertices": model.mesh_vert[v:v+n].reshape(-1).tolist(),
                         "indices": model.mesh_face[f:f+m].reshape(-1).tolist()})
        elif category == mujoco.mjtGeom.mjGEOM_BOX:
            item["type"] = "box"
        elif category == mujoco.mjtGeom.mjGEOM_CYLINDER:
            item["type"] = "cylinder"
        else:
            continue
        if name == "piece_body" and mesh is not None:
            vertices = np.asarray(mesh["vertices"]).reshape(-1, 3) / 1000
            origin = np.asarray(mesh["bounds_mm"][0]) / 1000 + model.geom_pos[index]
            item.update(type="mesh", vertices=(vertices - origin).ravel().tolist(),
                        indices=mesh["indices"])
        geometry.append(index)
        visuals.append(item)
    frames = []
    for step in trajectory.steps:
        data.qpos[:] = step["qpos"]
        data.mocap_pos[0] = np.asarray(step["piece_mm"]) / 1000
        q = step["piece_xyzw"]
        data.mocap_quat[0] = [q[3], *q[:3]]
        mujoco.mj_forward(model, data)
        orientations = Rotation.from_matrix(data.geom_xmat[geometry].reshape((-1, 3, 3))).as_quat()
        frames.append({"t": step["t"], "step": step["step"],
                       "positions": data.geom_xpos[geometry].reshape(-1).tolist(),
                       "quaternions": orientations.reshape(-1).tolist()})
    diagnostic = trajectory.diagnostic
    if diagnostic and diagnostic.get("geom_ids"):
        diagnostic = {**diagnostic, "body_ids": [
            int(model.geom_bodyid[index]) for index in diagnostic["geom_ids"]
        ]}
    return {"scenario_id": trajectory.scenario_id, "status": trajectory.status,
            "diagnostic": diagnostic, "geometry": visuals, "frames": frames}
