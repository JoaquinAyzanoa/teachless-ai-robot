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
PAGE_WIDTH, PAGE_HEIGHT = 1050, 742.5
UNITS_PER_MM = 2.5  # A3 paper width is 420 mm.
INK = "#162437"
DIMENSION = "#344762"
SCALES = ((5, "5:1"), (2, "2:1"), (1, "1:1"), (.5, "1:2"), (.2, "1:5"), (.1, "1:10"))
VIEWS = (
    ("top", (0, 0, 1), (1, 0, 0)),
    ("front", (0, -1, 0), (1, 0, 0)),
    ("right", (1, 0, 0), (0, 1, 0)),
)


def elem(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key.rstrip("_").replace("_", "-"): str(value) for key, value in attrs.items()})


def project_edges(solid, normal, horizontal):
    transform = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*normal), gp_Dir(*horizontal))
    algorithm = HLRBRep_Algo()
    algorithm.Add(solid.wrapped)
    algorithm.Projector(HLRAlgo_Projector(transform))
    algorithm.Update()
    algorithm.Hide()
    shapes = HLRBRep_HLRToShape(algorithm)
    def paths(compounds):
        result = []
        for shape in compounds:
            if shape.IsNull():
                continue
            BRepLib.BuildCurves3d_s(shape)
            for edge in cq.Shape.cast(shape).Edges():
                count = 2 if edge.geomType() == "LINE" else 48
                result.append([(p.x, p.y) for p in (edge.positionAt(i / (count - 1)) for i in range(count))])
        return result

    return (
        paths((shapes.VCompound(), shapes.OutLineVCompound())),
        paths((shapes.HCompound(), shapes.OutLineHCompound())),
    )


def transform(left, top, anchor_x, anchor_y, scale):
    def screen(point):
        return (round(left + (point[0] - anchor_x) * scale, 4),
                round(top - (point[1] - anchor_y) * scale, 4))
    return screen


def line(group, a, b, **attrs):
    elem(group, "line", x1=a[0], y1=a[1], x2=b[0], y2=b[1], **attrs)


def contour(group, points, **attrs):
    elem(group, "polyline", points=" ".join(f"{x},{y}" for x, y in points), fill="none", **attrs)


def lettering(group, label, x, y, **attrs):
    elem(group, "text", x=x, y=y, **attrs).text = label


def number(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def arrow(group, tip, direction):
    x, y = tip
    dx, dy = direction
    base = (x - 8 * dx, y - 8 * dy)
    points = [tip, (base[0] - 2.3 * dy, base[1] + 2.3 * dx),
              (base[0] + 2.3 * dy, base[1] - 2.3 * dx)]
    elem(group, "polygon", points=" ".join(f"{a},{b}" for a, b in points), fill=DIMENSION, stroke="none")


def draw_dimension(parent, identifier, label, a, b, ordinate, *, vertical=False, title=None):
    """Draw witness lines and arrowheads anchored to the projected endpoints."""
    group = elem(parent, "g", id=identifier, stroke=DIMENSION, stroke_width=.85, fill=DIMENSION)
    elem(group, "title").text = title or label
    parallel = int(vertical)
    normal = 1 - parallel

    def point(p, n):
        return (n, p) if vertical else (p, n)

    start, end = sorted((a, b), key=lambda pt: pt[parallel])
    p, q = start[parallel], end[parallel]
    for anchor in (start, end):
        direction = 1 if ordinate >= anchor[normal] else -1
        line(group, point(anchor[parallel], anchor[normal] + 2 * direction),
             point(anchor[parallel], ordinate + 5 * direction), class_="extension-line")
    # Keep arrowheads legible even when the measured span is only a few pixels.
    outside = q - p < max(30, 7 * len(label) + 10)
    line(group, point(p - (14 if outside else 0), ordinate), point(q + (14 if outside else 0), ordinate),
         class_="dimension-line")
    direction = 1 if outside else -1
    arrow(group, point(p, ordinate), point(direction, 0))
    arrow(group, point(q, ordinate), point(-direction, 0))
    middle = (p + q) / 2
    tx, ty = point(middle, ordinate - 7)
    if outside:
        tx, ty = point(p - 18 if vertical else q + 18, ordinate)
    text_width = max(18, 8 * len(label))
    if vertical:
        tx -= text_width / 2 + 3 if not outside else 0
    size = 14
    lettering(group, label, tx, ty + (5 if vertical or outside else 0), text_anchor="middle" if vertical or not outside else "start",
              font_size=size, stroke="#fff", stroke_width=3, paint_order="stroke")
    return [round(tx - (text_width / 2 if vertical or not outside else 0) - 5, 3),
            round(ty - (9 if vertical or outside else 15), 3), text_width + 10, 22]


def draw_contours(svg, view_id, visible, hidden, screen):
    if not visible:
        raise ValueError(f"No projected contours in {view_id}")
    group = elem(svg, "g", id=f"view-{view_id}")
    for path in hidden:
        contour(group, map(screen, path), stroke="#667487", stroke_width=.9, stroke_dasharray="5 3")
    for path in visible:
        contour(group, map(screen, path), stroke=INK, stroke_width=1.65, stroke_linejoin="round")
    return group


def view_caption(svg, label, x, y):
    lettering(svg, label, x, y, font_size=13, fill=DIMENSION, letter_spacing=1.15,
              text_anchor="middle", font_weight=600)


def scales_for(max_scale):
    for ratio, label in SCALES:
        if UNITS_PER_MM * ratio <= max_scale:
            return UNITS_PER_MM * ratio, label
    return max_scale, f"1:{number(UNITS_PER_MM / max_scale)}"


def extent(paths):
    xs, ys = zip(*(point for path in paths for point in path))
    return min(xs), max(xs), min(ys), max(ys)


def top_pockets(solid, lo, hi):
    """Find upward-facing, enclosed rectangular floors and verify the opening."""
    tolerance = 1e-4
    for face in solid.Faces():
        if face.geomType() != "PLANE" or face.normalAt().z < .9999:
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


def annotate_pockets(group, solid, lo, hi, screen, plan_paths):
    plan_vertices = {tuple(round(value, 4) for value in p) for path in plan_paths for p in path}
    top_vertices = {(round(p.x, 4), round(p.y, 4)) for p in (vertex.Center() for vertex in solid.Vertices())
                    if math.isclose(p.z, hi[2], abs_tol=1e-4)}
    pockets = sorted(top_pockets(solid, lo, hi), key=lambda box: (box.xmin, box.ymin, box.zmax))
    dimensions = []
    for index, box in enumerate(pockets, 1):
        corners = [(box.xmin, box.ymin), (box.xmax, box.ymin),
                   (box.xmax, box.ymax), (box.xmin, box.ymax)]
        if any(tuple(round(value, 4) for value in corner) not in plan_vertices & top_vertices for corner in corners):
            continue
        depth = hi[2] - box.zmax
        bounds = ((box.xmin, box.ymin, box.zmax), (box.xmax, box.ymax, hi[2]))
        cavity = cq.Solid.makeBox(box.xlen, box.ylen, depth, cq.Vector(*bounds[0]))
        if solid.intersect(cavity).Volume() > 1e-5:
            continue
        a, b, c, d = map(screen, corners)
        feature = f"pocket-{index}"

        def dimension(parameter, label, value, axis, anchors, references, segments=()):
            data = {
                "dimension_id": f"dim-{feature}-{parameter}", "feature_id": feature, "parameter_id": parameter,
                "label": f"Pocket {index} {label}", "view_id": "top", "value_mm": value, "axis": axis,
                "anchors_mm": anchors, "projected_anchors": [point[:2] for point in anchors],
                "reference_options": references, "pocket_bounds_mm": bounds, "selection_segments": segments,
            }
            dimensions.append(data)
            return data

        def linear(parameter, label, value, axis, anchors, start, end, ordinate, references, segments=()):
            item = dimension(parameter, label, value, axis, anchors, references, segments)
            item["hit_box"] = draw_dimension(group, item["dimension_id"], number(value), start, end, ordinate,
                                              vertical=axis == 1, title=f"{item['label']} {number(value)} mm")

        def rim(corner):
            return (*corner, hi[2])

        span_refs = ["min", "max", "center"]
        linear("length", "length", box.xlen, 0, (rim(corners[0]), rim(corners[1])), a, b,
               a[1] + 25, span_refs, ((a, b), (d, c)))
        linear("width", "width", box.ylen, 1, (rim(corners[1]), rim(corners[2])), b, c,
               b[0] + 25, span_refs, ((a, d), (b, c)))
        outer = [(lo[0], lo[1]), (lo[0], hi[1]), (hi[0], lo[1]), (hi[0], hi[1])]
        if len(pockets) == 1 and all(tuple(round(v, 4) for v in point) in top_vertices for point in outer):
            left_top, right_bottom = map(screen, (outer[1], outer[2]))
            linear("offset-x", "offset from left face", box.xmin - lo[0], 0,
                   (rim(outer[1]), rim(corners[3])), left_top, d, left_top[1] - 18, ["min"])
            linear("offset-y", "offset from front face", box.ymin - lo[1], 1,
                   (rim(outer[2]), rim(corners[1])), right_bottom, b, right_bottom[0] + 30, ["min"])

        target = ((c[0] + a[0]) / 2, c[1])
        bend = (target[0] + 24, target[1] - 25)
        item = dimension("depth", "depth", depth, 2, (bounds[0], rim(corners[0])), ["max"], ((target, bend),))
        note = elem(group, "g", id=item["dimension_id"])
        line(note, target, bend, stroke=DIMENSION, stroke_width=.85)
        arrow(note, target, (-.69, .72))
        label = f"{number(depth)} DEEP"
        lettering(note, label, bend[0] + 4, bend[1], fill=DIMENSION,
                  font_size=14, stroke="#fff", stroke_width=3, paint_order="stroke")
        item["hit_box"] = [bend[0] + 1, bend[1] - 17, max(28, len(label) * 9), 23]
    return dimensions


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
    def project(p):
        point = p - origin
        return (point.dot(u), point.dot(normal_axis))

    contours = []
    for edge in section.edges().vals():
        count = 2 if edge.geomType() == "LINE" else 32
        points = []
        for i in range(count):
            points.append(project(edge.positionAt(i / (count - 1))))
        contours.append(points)
    triangles = []
    for face in section.faces().vals():
        vertices, indices = face.tessellate(.1)
        triangles.extend([project(vertices[i]) for i in triangle] for triangle in indices)
    return contours, triangles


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
            if half <= 1e-6:
                continue
            offset = u if key == "diameter" else z
            dimensions.append({
                "dimension_id": f"dim-{feature_id}-{key}", "feature_id": feature_id,
                "parameter_id": key, "view_id": f"section-{index}",
                "label": f"Cylinder {index} {key}", "value_mm": face[f"{key}_mm"],
                "face_id": face["id"], "center_mm": face["center"], "axis_vector": face["axis"],
                "anchors_mm": [(center - offset * half).toTuple(),
                               (center + offset * half).toTuple()],
                "projected_anchors": [(-half, 0), (half, 0)] if key == "diameter"
                else [(0, -half), (0, half)],
                "reference_options": ["axis"] if key == "diameter" else ["min", "max"],
            })
    return dimensions, cylinders


def section_letter(index):
    letter = chr(ord("A") + (index - 1) % 26)
    return letter if index <= 26 else f"{letter}{(index - 1) // 26 + 1}"


def draw_cut_line(group, face, index, screen, lo, hi):
    if abs(face["axis"][2]) < .9999:
        return
    x, y = face["center"][:2]
    cx, cy = screen((x, y))
    for a, b in [((cx - 9, cy), (cx + 9, cy)), ((cx, cy - 9), (cx, cy + 9))]:
        line(group, a, b, stroke=DIMENSION, stroke_width=.85, class_="center-mark")
    # Place the cut ends outside the part. Keep the line through the view light
    # so it can be distinguished from the solid contours.
    a = screen((x, hi[1]))
    b = screen((x, lo[1]))
    label = section_letter(index)
    cut_end_offset = 28
    line(group, (cx, a[1] - cut_end_offset), (cx, b[1] + cut_end_offset),
         stroke=DIMENSION, stroke_width=.7, stroke_dasharray="12 3 2 3")
    for endpoint, offset in ((a, -cut_end_offset), (b, cut_end_offset)):
        tip = (cx + (14 if face["axis"][2] > 0 else -14), endpoint[1] + offset)
        line(group, (cx, tip[1]), tip, stroke=DIMENSION, stroke_width=.85)
        arrow(group, tip, (1 if face["axis"][2] > 0 else -1, 0))
        lettering(group, label, tip[0], tip[1] - 5, font_size=12, text_anchor="middle", fill=DIMENSION)


def draw_section(svg, solid, face, index, dimensions, x, y):
    paths, triangles = section_paths(solid, face["center"], face["axis"])
    if not paths:
        raise ValueError(f"No cut contours in section {index}")
    left, right, bottom, top = extent(paths)
    scale, ratio = scales_for(min(290 / max(right - left, .001), 86 / max(top - bottom, .001)))
    center = x + 172
    screen = transform(center - (right - left) * scale / 2, y + 34, left, top, scale)
    if triangles:
        target = elem(svg, "g", id=f"hatch-section-{index}", fill="url(#section-hatch)")
        elem(target, "path", d=" ".join(
            "M " + " L ".join(f"{px} {py}" for px, py in map(screen, triangle)) + " Z" for triangle in triangles
        ))
    group = draw_contours(svg, f"section-{index}", paths, [], screen)
    view_caption(group, f"{section_letter(index)}–{section_letter(index)}  /  {ratio}", center, y + 144)

    for dimension in dimensions:
        vertical = dimension["parameter_id"] == "depth"
        half_diameter, half_depth = face["diameter_mm"] / 2, face["depth_mm"] / 2
        # The measurement stays linked to the cylinder axis in the map.
        # Witness lines reach the actual cut edges of that cylinder.
        anchors = ((half_diameter, -half_depth), (half_diameter, half_depth)) if vertical else (
            (-half_diameter, half_depth), (half_diameter, half_depth))
        a, b = map(screen, anchors)
        value = number(dimension["value_mm"])
        dimension["hit_box"] = draw_dimension(
            group, dimension["dimension_id"], value if vertical else f"⌀{value}", a, b,
            screen((right, top))[0] + 30 if vertical else y + 14,
            vertical=vertical, title=f"{dimension['label']} {value} mm",
        )


def draw_title(svg, height, ratio):
    y = height - 79
    elem(svg, "rect", x=24, y=24, width=1002, height=height - 48, fill="none", stroke=INK, stroke_width=1)
    line(svg, (24, y), (1026, y), stroke=INK)
    for x in (565, 730, 895):
        line(svg, (x, y), (x, height - 24), stroke=INK)
    fields = ((42, "ROBOT VARIANTS", "Part geometry"),
              (582, "PROJECTION", "Third angle"), (747, "MAIN SCALE", ratio), (912, "UNITS", "mm"))
    for x, label, value in fields:
        lettering(svg, label, x, y + 18, fill=DIMENSION, font_size=10, letter_spacing=1.2)
        lettering(svg, value, x, y + 39, fill=INK, font_size=15, font_weight=600)
    lettering(svg, "ORTHOGRAPHIC VIEWS", 1007, 57, fill=DIMENSION, text_anchor="end",
              font_size=11, letter_spacing=1.35)


def drawing_sheet(solid, revision):
    report = describe(solid)
    lo, hi = report["bounds_mm"]
    length, width, thickness = report["size_mm"]
    dimensions, cylinders = specifications(report)
    scale, ratio = scales_for(min(608 / max(length + width, .001),
                                  300 / max(width + thickness, .001), 505 / max(length, .001)))
    top_y = 108
    front_y = top_y + width * scale + 115
    front_bottom = front_y + thickness * scale
    section_y = max(497, front_bottom + 62)
    section_rows = math.ceil(len(cylinders) / 2)
    height = max(PAGE_HEIGHT, section_y + section_rows * 169 + 90 if section_rows else front_bottom + 115)
    svg = ET.Element("svg", {"xmlns": SVG, "viewBox": f"0 0 {PAGE_WIDTH} {height}",
                             "width": "420mm", "height": f"{height / UNITS_PER_MM}mm",
                             "font-family": "Arial, sans-serif"})
    elem(svg, "rect", width=PAGE_WIDTH, height=height, fill="#ffffff")
    defs = elem(svg, "defs")
    hatch = elem(defs, "pattern", id="section-hatch", width=7, height=7,
                 patternUnits="userSpaceOnUse", patternTransform="rotate(45)")
    line(hatch, (0, 0), (0, 7), stroke="#8291a3", stroke_width=1.3)
    draw_title(svg, height, ratio)

    left = 123
    right = left + length * scale + 117
    plan_bottom = top_y + width * scale
    locations = {
        "top": (left, top_y, lo[0], hi[1]),
        "front": (left, front_y, lo[0], hi[2]),
        "right": (right, front_y, lo[1], hi[2]),
    }
    ordinates = {"dim-length": plan_bottom + 38, "dim-width": left - 35, "dim-height": left - 35}
    for view, normal, horizontal in VIEWS:
        visible, hidden = project_edges(solid, normal, horizontal)
        screen = transform(*locations[view], scale)
        group = draw_contours(svg, view, visible, hidden, screen)
        for dimension in dimensions:
            if dimension["view_id"] != view:
                continue
            value = number(dimension["value_mm"])
            vertical = dimension["axis"] != 0
            ordinate = ordinates[dimension["dimension_id"]]
            points = [screen(point) for path in visible for point in path]
            parallel = int(vertical)
            a, b = (min(points, key=lambda p: (sign * p[parallel], abs(p[1 - parallel] - ordinate)))
                    for sign in (1, -1))
            dimension["hit_box"] = draw_dimension(
                group, dimension["dimension_id"], value, a, b, ordinate,
                vertical=vertical, title=f"{dimension['label']} {value} mm",
            )
        if view == "top":
            dimensions.extend(annotate_pockets(group, solid, lo, hi, screen, visible))
            for index, face in enumerate(cylinders, 1):
                draw_cut_line(group, face, index, screen, lo, hi)
        view_caption(group, view.upper(), locations[view][0] + (width if view == "right" else length) * scale / 2,
                     plan_bottom + 72 if view == "top" else front_bottom + 27)

    visible, _ = project_edges(solid, (1, -1, 1), (1, 1, 0))
    x0, x1, y0, y1 = extent(visible)
    iso_scale = min(224 / max(x1 - x0, .001), 152 / max(y1 - y0, .001))
    iso_screen = transform(857 - (x1 - x0) * iso_scale / 2, 114, x0, y1, iso_scale)
    draw_contours(svg, "isometric", visible, [], iso_screen)
    view_caption(svg, "ISOMETRIC", 857, 132 + (y1 - y0) * iso_scale)

    for index, face in enumerate(cylinders, 1):
        view_id = f"section-{index}"
        draw_section(svg, solid, face, index, [d for d in dimensions if d["view_id"] == view_id],
                     141 + (index - 1) % 2 * 399, section_y + (index - 1) // 2 * 169)
    for dimension in dimensions:
        x, y, w, h = dimension["hit_box"]
        region_width, region_height = 230, 160
        elem(svg, "view", id=f"inspect-{dimension['dimension_id']}",
             viewBox=f"{max(0, x + w / 2 - region_width / 2)} {max(0, y + h / 2 - region_height / 2)} "
                     f"{region_width} {region_height}")
    return svg, {"revision_id": revision, "sheet_version": 2,
                 "width": PAGE_WIDTH, "height": height, "dimensions": dimensions}


def main():
    job = json.loads(Path("/input/manifest.json").read_text())
    solid, _ = read_one_solid(Path("/input/model.step"))
    svg, mapping = drawing_sheet(solid, job["revision_id"])
    ET.ElementTree(svg).write("/output/drawing.svg", encoding="unicode")
    Path("/output/drawing-map.json").write_text(json.dumps(mapping, allow_nan=False))


if __name__ == "__main__":
    main()
