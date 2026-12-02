"""Measure geometry on the trusted side of the CAD boundary."""

import math

import cadquery as cq


def vector(point):
    if hasattr(point, "toTuple"):
        return point.toTuple()
    return point.X(), point.Y(), point.Z()


def rectangular_floors(solid, lo, hi, direction=1):
    tolerance = 1e-4
    for face in solid.Faces():
        if face.geomType() != "PLANE" or direction * face.normalAt().z < .9999:
            continue
        edges = face.outerWire().Edges()
        if len(edges) != 4:
            continue
        box = face.BoundingBox()
        if (box.zlen > tolerance or box.zmin <= lo[2] + tolerance or box.zmax >= hi[2] - tolerance
                or box.xmin <= lo[0] + tolerance or box.xmax >= hi[0] - tolerance
                or box.ymin <= lo[1] + tolerance or box.ymax >= hi[1] - tolerance
                or any(edge.geomType() != "LINE" for edge in edges)
                or not math.isclose(sum(edge.Length() for edge in edges), 2 * (box.xlen + box.ylen),
                                    abs_tol=tolerance)):
            continue
        yield box


def through_bore(solid, midpoint, axis, depth, radius, area, bounds):
    if not math.isclose(area, math.tau * radius * depth, rel_tol=1e-5, abs_tol=1e-5):
        return False
    span = math.dist(*bounds) + 1
    path = cq.Edge.makeLine(midpoint - axis * span, midpoint + axis * span)
    return not any(edge.Length() > 1e-5 for edge in solid.intersect(path).Edges())


def floor_bores(report, pocket_floor):
    """Find vertical through holes bounded by this pocket floor and the outer base."""
    low, high = pocket_floor
    base_z = report["bounds_mm"][0][2]
    tolerance = 1e-4
    result = []
    for face in report["faces"]:
        if not face.get("through") or abs(face["axis"][2]) < 1 - tolerance:
            continue
        x, y, z = face["axis_midpoint"]
        radius, half_depth = face["diameter_mm"] / 2, face["depth_mm"] / 2
        if (abs(z - half_depth - base_z) <= tolerance and abs(z + half_depth - low[2]) <= tolerance
                and low[0] + tolerance < x - radius < x + radius < high[0] - tolerance
                and low[1] + tolerance < y - radius < y + radius < high[1] - tolerance):
            result.append(face)
    return result


def describe(solid, *, sketch=False):
    box = solid.BoundingBox()
    bounds = [[box.xmin, box.ymin, box.zmin], [box.xmax, box.ymax, box.zmax]]
    features = []
    for index, face in enumerate(solid.Faces()):
        data = {"id": f"face-{index}", "kind": face.geomType(),
                "center": vector(face.Center()), "area_mm2": face.Area()}
        if data["kind"] == "CYLINDER":
            cylinder = face._geomAdaptor().Cylinder()
            data["axis"] = vector(cylinder.Axis().Direction())
            data["axis_origin"] = vector(cylinder.Location())
            data["diameter_mm"] = 2 * cylinder.Radius()
            projections = [cq.Vector(vertex.Center()).dot(cq.Vector(*data["axis"]))
                           for vertex in face.Vertices()]
            data["depth_mm"] = max(projections) - min(projections) if projections else 0
            if sketch and projections and data["depth_mm"] > 1e-5:
                axis, origin = cq.Vector(*data["axis"]), cq.Vector(*data["axis_origin"])
                midpoint = origin + axis * ((max(projections) + min(projections)) / 2 - origin.dot(axis))
                data["axis_midpoint"] = vector(midpoint)
                data["through"] = through_bore(
                    solid, midpoint, axis, data["depth_mm"], cylinder.Radius(), data["area_mm2"], bounds,
                )
        features.append(data)
    report = {
        "bounds_mm": bounds,
        "size_mm": [box.xlen, box.ylen, box.zlen],
        "volume_mm3": solid.Volume(), "faces": features,
        "edges": [
            {"kind": edge.geomType(), "start": vector(edge.startPoint()), "end": vector(edge.endPoint()),
             "length_mm": edge.Length()} for edge in solid.Edges()
        ],
    }
    if sketch:
        report["pockets"] = []
        for opening, direction in (("max", 1), ("min", -1)):
            for floor in rectangular_floors(solid, *bounds, direction):
                limits = [[floor.xmin, floor.ymin, floor.zmin], [floor.xmax, floor.ymax, floor.zmax]]
                holes = floor_bores(report, limits) if opening == "max" else []
                report["pockets"].append({"bounds_mm": limits, "opening": opening,
                                          "floor_bore_ids": [face["id"] for face in holes]})
    return report
