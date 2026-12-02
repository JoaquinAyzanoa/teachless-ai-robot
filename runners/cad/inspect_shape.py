"""Measure geometry on the trusted side of the CAD boundary."""

import cadquery as cq


def vector(point):
    if hasattr(point, "toTuple"):
        return point.toTuple()
    return point.X(), point.Y(), point.Z()


def describe(solid):
    box = solid.BoundingBox()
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
        features.append(data)
    return {
        "bounds_mm": [[box.xmin, box.ymin, box.zmin], [box.xmax, box.ymax, box.zmax]],
        "size_mm": [box.xlen, box.ylen, box.zlen],
        "volume_mm3": solid.Volume(), "faces": features,
        "edges": [
            {"kind": edge.geomType(), "start": vector(edge.startPoint()), "end": vector(edge.endPoint()),
             "length_mm": edge.Length()} for edge in solid.Edges()
        ],
    }
