"""Find opposing planar CAD faces usable by the reference cell's parallel jaws."""

from dataclasses import dataclass

import numpy as np

from backend.app.domain.grasp import GraspPair, SupportProposal
from backend.app.tools.cell import profile, robot_policy

@dataclass(frozen=True)
class Patch:
    face_id: str
    triangles: np.ndarray

    def contains(self, point):
        """Check a point against the planar triangles, including tessellation seams."""
        a, b, c = self.triangles.transpose(1, 0, 2)
        edges = np.stack((b - a, c - b, a - c), axis=1)
        delta = point - self.triangles
        signed = edges[..., 0] * delta[..., 1] - edges[..., 1] * delta[..., 0]
        return bool(np.any(np.all(signed >= -1e-8, axis=1) | np.all(signed <= 1e-8, axis=1)))


def exterior_patches(mesh):
    bounds = np.asarray(mesh["bounds_mm"])
    size = bounds[1] - bounds[0]
    vertices = np.asarray(mesh["vertices"]).reshape(-1, 3) - bounds[0]
    triangles = vertices[np.asarray(mesh["indices"], dtype=int).reshape(-1, 3)]
    result = {(axis, end): [] for axis in range(3) for end in (0, 1)}
    tolerance = profile().cad_mm
    for face in mesh["faces"]:
        face_triangles = triangles[face["start"]:face["start"] + face["count"]]
        for (axis, end), patches in result.items():
            if not len(face_triangles) or not np.all(
                np.abs(face_triangles[..., axis] - end * size[axis]) <= tolerance
            ):
                continue
            projected = np.delete(face_triangles, axis, axis=2)
            a, b, c = projected.transpose(1, 0, 2)
            ab, ac = b - a, c - a
            area = abs(ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0])
            if np.any(usable := area > 1e-8):
                patches.append(Patch(face["face_id"], projected[usable]))
    return size, result


def shared_contact(first, second, preferred, fixed_x):
    a, b = first.triangles.reshape(-1, 2), second.triangles.reshape(-1, 2)
    lo, hi = np.maximum(a.min(axis=0), b.min(axis=0)), np.minimum(a.max(axis=0), b.max(axis=0))
    if np.any(hi <= lo):
        return None
    samples = [np.clip(preferred, lo, hi), (lo + hi) / 2]
    samples.extend([*first.triangles.mean(axis=1), *second.triangles.mean(axis=1)])
    samples.extend(np.array([x, y]) for x in np.linspace(lo[0], hi[0], 9)[1:-1]
                   for y in np.linspace(lo[1], hi[1], 9)[1:-1])
    for point in sorted(samples, key=lambda point: np.linalg.norm(point - preferred)):
        if fixed_x is not None:
            point = point.copy()
            point[0] = fixed_x
        if first.contains(point) and second.contains(point):
            return point
    return None


def propose_grasps(mesh, *, grasp_x_mm=None):
    return geometric_grasps(mesh, grasp_x_mm=grasp_x_mm, aperture_mm=robot_policy().gripper_aperture_mm)


def geometric_grasps(mesh, *, grasp_x_mm=None, aperture_mm=None):
    size, patches = exterior_patches(mesh)
    tolerance = profile().cad_mm
    proposals = []
    for (vertical, bottom), resting in patches.items():
        if not resting:
            continue
        support_faces = tuple(p.face_id for p in resting)
        pairs = []
        # Prefer grasping across a transverse axis. Keep the approved longitudinal
        # point when there is one, including when both jaws close along that axis.
        for axis in (axis for axis in (1, 2, 0) if axis != vertical):
            width = float(size[axis])
            if aperture_mm is not None and not aperture_mm[0] <= width <= aperture_mm[1]:
                continue
            aim = size / 2
            aim[vertical] = min(size[vertical] - 1, max(2, size[vertical] * .75))
            if bottom:
                aim[vertical] = size[vertical] - aim[vertical]
            if grasp_x_mm is not None:
                if axis == 0 and abs(aim[0] - grasp_x_mm) > tolerance:
                    continue
                aim[0] = grasp_x_mm
            preferred = np.delete(aim, axis)
            same_axis = []
            for first in patches[axis, 0]:
                for second in patches[axis, 1]:
                    fixed_x = grasp_x_mm if axis != 0 else None
                    point = shared_contact(first, second, preferred, fixed_x)
                    if point is None:
                        continue
                    contacts = tuple(tuple(np.insert(point, axis, end * width)) for end in (0, 1))
                    pair = GraspPair(faces=(first.face_id, second.face_id),
                                     contact_points_mm=contacts, width_mm=width)
                    same_axis.append((float(np.linalg.norm(point - preferred)), pair))
            pairs.extend(pair for _, pair in sorted(same_axis, key=lambda item: (item[0], item[1].faces)))
        proposals.append(SupportProposal(axis=vertical, end=bottom, support_faces=support_faces, pairs=tuple(pairs)))
    return tuple(proposals)


def grasps_for_pose(supports, rotation):
    local_up = rotation.inv().apply([0, 0, 1])
    axis = int(np.argmax(np.abs(local_up)))
    # A stable provided pose is required for this planar support planner.
    if abs(local_up[axis]) < 1 - 1e-6:
        return ()
    end = int(local_up[axis] < 0)
    return next((support.pairs for support in supports if (support.axis, support.end) == (axis, end)), ())
