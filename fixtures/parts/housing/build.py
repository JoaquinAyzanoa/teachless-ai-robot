"""Generate the reference solid. Agents receive the resulting STEP."""

import cadquery as cq


def build(length=100, left_diameter=8, right_diameter=8):
    body = cq.Workplane("XY").box(length, 40, 16, centered=(False, False, False))
    cavity = cq.Workplane("XY", origin=(12, 8, 6)).box(
        length - 24, 24, 10, centered=(False, False, False)
    )
    body = body.cut(cavity)
    for x, diameter in ((25, left_diameter), (75, right_diameter)):
        body = body.cut(cq.Workplane("XY").center(x, 20).circle(diameter / 2).extrude(6))
    return body


if __name__ == "__main__":
    cq.exporters.export(build(), "/output/housing.step")
