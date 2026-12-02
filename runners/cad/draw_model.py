"""Generate orthographic contours and their selectable dimension map."""

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import cadquery as cq
from OCP.BRepLib import BRepLib
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from import_step import read_one_solid
from inspect_shape import describe

SVG = "http://www.w3.org/2000/svg"
VIEWS = (
    ("top", (0, 0, 1), (1, 0, 0)),
    ("front", (0, -1, 0), (1, 0, 0)),
    ("right", (1, 0, 0), (0, 1, 0)),
)


def elem(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.replace("_", "-"): str(value) for key, value in attrs.items()})


def project_edges(solid, normal, horizontal):
    transform = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*normal), gp_Dir(*horizontal))
    algorithm = HLRBRep_Algo()
    algorithm.Add(solid.wrapped)
    algorithm.Projector(HLRAlgo_Projector(transform))
    algorithm.Update()
    algorithm.Hide()
    shapes = HLRBRep_HLRToShape(algorithm)
    paths = []
    for shape in (shapes.VCompound(), shapes.OutLineVCompound(), shapes.Rg1LineVCompound()):
        if shape.IsNull():
            continue
        BRepLib.BuildCurves3d_s(shape)
        for edge in cq.Shape.cast(shape).Edges():
            count = 2 if edge.geomType() == "LINE" else 32
            paths.append([(p.x, p.y) for p in (edge.positionAt(i / (count - 1)) for i in range(count))])
    return paths


def draw_view(svg, view_id, paths, index, dimensions):
    if not paths:
        raise ValueError(f"No projected contours in {view_id}")
    width, height = 360, 260
    ox, oy = 15 + index % 2 * 375, 15 + index // 2 * 275
    xs, ys = zip(*(point for path in paths for point in path))
    left, right, bottom, top = min(xs), max(xs), min(ys), max(ys)
    viewport_height = height - 90
    scale = min((width - 72) / max(right - left, .001),
                (viewport_height - 45) / max(top - bottom, .001))
    group = elem(svg, "g", id=f"view-{view_id}")
    elem(group, "rect", x=ox, y=oy, width=width, height=height, rx=8, fill="#ffffff", stroke="#cfd9e6")
    elem(group, "text", x=ox + 12, y=oy + 22, fill="#0d2a52", font_size=14).text = view_id.upper()

    def screen(point):
        x, y = point
        return (round(ox + width / 2 + (x - (left + right) / 2) * scale, 4),
                round(oy + 22 + viewport_height / 2 - (y - (bottom + top) / 2) * scale, 4))

    for edge_index, path in enumerate(paths):
        points = [screen(point) for point in path]
        elem(group, "polyline", id=f"{view_id}-edge-{edge_index}",
             points=" ".join(f"{x},{y}" for x, y in points),
             fill="none", stroke="#243c58", stroke_width=1.5)
    for position, dimension in enumerate(dimensions):
        y = oy + height - 52 + position * 19
        nominal = f"{dimension['value_mm']:.3f}".rstrip("0").rstrip(".")
        label = f"{dimension['label']}  {nominal} mm"
        dim_group = elem(group, "g", id=dimension["dimension_id"])
        elem(dim_group, "title").text = label
        if dimension.get("projected_anchors"):
            coords = [screen(tuple(anchor)) for anchor in dimension["projected_anchors"]]
            a, b = coords
            elem(dim_group, "line", x1=a[0], y1=a[1], x2=b[0], y2=b[1],
                 stroke="#1a6ff0", stroke_width=1.5)
        elem(dim_group, "text", x=ox + 24, y=y, fill="#0d2a52", font_size=14).text = label
        dimension["hit_box"] = [ox + 12, y - 15, width - 24, 18]


def section_axes(axis):
    # The section plane contains this cylinder axis. Its transverse direction
    # follows the world's least parallel axis, which also handles angled holes.
    normal_axis = cq.Vector(*axis).normalized()
    basis = min((cq.Vector(1, 0, 0), cq.Vector(0, 1, 0), cq.Vector(0, 0, 1)),
                key=lambda vector: abs(vector.dot(normal_axis)))
    u = basis.cross(normal_axis).normalized()
    normal = u.cross(normal_axis).normalized()
    return u, normal_axis, normal


def section_paths(solid, center, axis):
    u, normal_axis, normal = section_axes(axis)
    origin = cq.Vector(*center)
    section = cq.Workplane(cq.Plane(origin=origin, xDir=u, normal=normal)).add(solid).section()
    contours = []
    for edge in section.edges().vals():
        count = 2 if edge.geomType() == "LINE" else 32
        points = []
        for i in range(count):
            point = edge.positionAt(i / (count - 1)) - origin
            points.append((point.dot(u), point.dot(normal_axis)))
        contours.append(points)
    return contours


def specifications(report):
    lo, hi = report["bounds_mm"]
    dimensions = []
    for axis, name, view in [
        (0, "length", "top"), (1, "width", "top"), (2, "height", "front"),
    ]:
        anchors = [list(lo), list(lo)]
        anchors[1][axis] = hi[axis]
        mapping = (0, 1) if view == "top" else (0, 2)
        dimensions.append({
            "dimension_id": f"dim-{name}", "feature_id": "body", "parameter_id": name,
            "view_id": view, "label": name.capitalize(), "value_mm": hi[axis] - lo[axis],
            "axis": axis, "anchors_mm": anchors,
            "projected_anchors": [[point[i] for i in mapping] for point in anchors],
            "reference_options": ["min", "max", "center"],
        })
    cylinders = sorted((f for f in report["faces"] if f["kind"] == "CYLINDER"),
                       key=lambda f: tuple(f["center"]))
    for index, face in enumerate(cylinders, 1):
        feature_id = f"cylinder-{index}"
        u, z, _ = section_axes(face["axis"])
        center = cq.Vector(*face["center"])
        for key in ("diameter", "depth"):
            half = face[f"{key}_mm"] / 2
            offset = u if key == "diameter" else z
            dimensions.append({
                "dimension_id": f"dim-{feature_id}-{key}", "feature_id": feature_id,
                "parameter_id": key, "view_id": f"section-{index}",
                "label": f"{feature_id.capitalize()} {key}", "value_mm": face[f"{key}_mm"],
                "face_id": face["id"], "center_mm": face["center"], "axis_vector": face["axis"],
                "anchors_mm": [(center - offset * half).toTuple(),
                               (center + offset * half).toTuple()],
                "projected_anchors": [(-half, 0), (half, 0)] if key == "diameter"
                else [(0, -half), (0, half)],
                "reference_options": ["axis"] if key == "diameter" else ["min", "max"],
            })
    return dimensions, cylinders


def main():
    job = json.loads(Path("/input/manifest.json").read_text())
    solid, _ = read_one_solid(Path("/input/model.step"))
    dimensions, cylinders = specifications(describe(solid))
    views = [(name, project_edges(solid, normal, horizontal)) for name, normal, horizontal in VIEWS]
    for index, face in enumerate(cylinders, 1):
        views.append((f"section-{index}", section_paths(solid, face["center"], face["axis"])))
    count_rows = math.ceil(len(views) / 2)
    width, height = 765, 15 + count_rows * 275
    svg = ET.Element("svg", {"xmlns": SVG, "viewBox": f"0 0 {width} {height}",
                             "font-family": "system-ui, sans-serif"})
    for index, (view, paths) in enumerate(views):
        draw_view(svg, view, paths, index, [d for d in dimensions if d["view_id"] == view])
    for dimension in dimensions:
        x, y, w, h = dimension["hit_box"]
        elem(svg, "view", id=f"inspect-{dimension['dimension_id']}",
             viewBox=f"{x - 8} {y - 60} {w + 16} {h + 90}")
    ET.ElementTree(svg).write("/output/drawing.svg", encoding="unicode")
    Path("/output/drawing-map.json").write_text(json.dumps({
        "revision_id": job["revision_id"], "width": width, "height": height, "dimensions": dimensions,
    }, allow_nan=False))


if __name__ == "__main__":
    main()
