"""Compare measured features and sampled boundaries in the supplied part frame."""

import math

import cadquery as cq
from OCP.BRepExtrema import BRepExtrema_DistShapeShape

from inspect_shape import describe


def samples(solid, resolution_mm):
    for index, face in enumerate(solid.Faces()):
        points, triangles = face.tessellate(resolution_mm)
        seen = set()
        for v in points + [v.Center() for v in face.Vertices()]:
            point = v.toTuple()
            if point not in seen:
                seen.add(point)
                yield f"face-{index}", point
        for a, b, c in triangles:
            vectors = [points[i] for i in (a, b, c)]
            yield f"face-{index}", ((vectors[0] + vectors[1] + vectors[2]) / 3).toTuple()


def direction(source, target, resolution_mm, max_samples=18000):
    surface = cq.Compound.makeCompound(target.Faces())
    worst = {"distance_mm": -1, "point_mm": None, "face_id": None}
    count = 0
    for face, point in samples(source, resolution_mm):
        if count == max_samples:
            return dict(worst, count=count, complete=False)
        vertex = cq.Vertex.makeVertex(*point)
        distance = BRepExtrema_DistShapeShape(vertex.wrapped, surface.wrapped)
        if not distance.IsDone():
            return dict(worst, count=count, complete=False)
        if distance.Value() > worst["distance_mm"]:
            worst = {"distance_mm": distance.Value(), "point_mm": point, "face_id": face}
        count += 1
    return dict(worst, count=count, complete=bool(count))


def radial_offset(first, second):
    axis = cq.Vector(*first["axis"])
    delta = cq.Vector(*first["axis_origin"]) - cq.Vector(*second["axis_origin"])
    return (delta - axis * delta.dot(axis)).Length


def cylinder_differences(reference, candidate, tolerance_mm):
    first = [face for face in reference["faces"] if face["kind"] == "CYLINDER"]
    second = [face for face in candidate["faces"] if face["kind"] == "CYLINDER"]
    differences = []
    for face in first:
        candidates = [
            other for other in second
            if radial_offset(face, other) <= tolerance_mm
            and abs(cq.Vector(*face["axis"]).dot(cq.Vector(*other["axis"]))) >= 1 - 1e-6
        ]
        if not candidates:
            differences.append({"face_id": face["id"], "reason": "missing-cylinder",
                                "point_mm": face["center"]})
            continue
        selected = min(candidates, key=lambda x: math.dist(x["center"], face["center"]))
        for key in ("diameter_mm", "depth_mm"):
            if abs(selected[key] - face[key]) > tolerance_mm:
                differences.append({"face_id": face["id"], "reason": key,
                                    "expected_mm": face[key], "actual_mm": selected[key],
                                    "point_mm": face["center"]})
    return differences


def compare(reference, candidate, tolerance_mm):
    original_data, candidate_data = describe(reference), describe(candidate)
    resolution = tolerance_mm / 5
    forward = direction(reference, candidate, resolution)
    backward = direction(candidate, reference, resolution)
    differences = cylinder_differences(original_data, candidate_data, tolerance_mm)
    for axis, (expected, observed) in enumerate(zip(original_data["size_mm"], candidate_data["size_mm"])):
        if abs(expected - observed) > tolerance_mm:
            differences.append({"reason": "extent", "axis": axis,
                                "expected_mm": expected, "actual_mm": observed})
    worst = max((forward, backward), key=lambda x: x["distance_mm"])
    complete = forward["complete"] and backward["complete"]
    return {
        "passed": complete and not differences and worst["distance_mm"] <= tolerance_mm,
        "complete": complete, "tolerance_mm": tolerance_mm, "resolution_mm": resolution,
        "source_to_model": forward, "model_to_source": backward,
        "worst_point_mm": worst["point_mm"], "discrepancies": differences,
        "candidate": candidate_data,
    }
