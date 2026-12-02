"""Find opposing planar CAD faces usable by the reference cell's parallel jaws."""

from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import PositiveFloat

from backend.app.domain.geometry import Contract, Identifier, Vector
from backend.app.tools.cell import profile, robot_policy

Support = Literal["base0", "left", "right"]
SUPPORT_PLANES = {"base0": (2, 0), "left": (1, 0), "right": (1, 1)}


class GraspPair(Contract):
    faces: tuple[Identifier, Identifier]
    contact_points_mm: tuple[Vector, Vector]
    width_mm: PositiveFloat


class SupportProposal(Contract):
    support: Support
    support_faces: tuple[Identifier, ...]
    pairs: tuple[GraspPair, ...]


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


def shared_contact(first, second, preferred):
    a, b = first.triangles.reshape(-1, 2), second.triangles.reshape(-1, 2)
    lo, hi = np.maximum(a.min(axis=0), b.min(axis=0)), np.minimum(a.max(axis=0), b.max(axis=0))
    if np.any(hi <= lo):
        return None
    samples = [np.clip(preferred, lo, hi), (lo + hi) / 2]
    samples.extend([*first.triangles.mean(axis=1), *second.triangles.mean(axis=1)])
    samples.extend(np.array([x, y]) for x in np.linspace(lo[0], hi[0], 9)[1:-1]
                   for y in np.linspace(lo[1], hi[1], 9)[1:-1])
    for point in sorted(samples, key=lambda point: np.linalg.norm(point - preferred)):
        if first.contains(point) and second.contains(point):
            return point
    return None


def propose_grasps(mesh):
    size, patches = exterior_patches(mesh)
    minimum, maximum = robot_policy().gripper_aperture_mm
    proposals = []
    for support, (vertical, bottom) in SUPPORT_PLANES.items():
        support_faces = tuple(p.face_id for p in patches[vertical, bottom])
        pairs = []
        if support_faces:
            # Try the transverse axis of the reference grasp first.
            for axis in (3 - vertical, 0):
                width = float(size[axis])
                if not minimum <= width <= maximum:
                    continue
                aim = size / 2
                aim[vertical] = min(size[vertical] - 1, max(2, size[vertical] * .75))
                if bottom:
                    aim[vertical] = size[vertical] - aim[vertical]
                preferred = np.delete(aim, axis)
                same_axis = []
                for first in patches[axis, 0]:
                    for second in patches[axis, 1]:
                        point = shared_contact(first, second, preferred)
                        if point is None:
                            continue
                        contacts = tuple(tuple(np.insert(point, axis, end * width)) for end in (0, 1))
                        pair = GraspPair(faces=(first.face_id, second.face_id),
                                         contact_points_mm=contacts, width_mm=width)
                        same_axis.append((float(np.linalg.norm(point - preferred)), pair))
                pairs.extend(pair for _, pair in sorted(same_axis, key=lambda item: (item[0], item[1].faces)))
        proposals.append(SupportProposal(support=support, support_faces=support_faces, pairs=tuple(pairs)))
    return tuple(proposals)
