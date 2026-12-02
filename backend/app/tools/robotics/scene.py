"""Kinematic model of the local demonstration cell."""

import mujoco

from backend.app.tools.cell import load_scene


def model_for(size_mm, *, obstacle=False):
    spec = load_scene()
    length, width, height = (value / 1000 for value in size_mm)
    piece = spec.worldbody.add_body(name="piece", mocap=True, pos=[0, 0, .1])
    if height > .008 and length > .03 and width > .02:
        wall = min(.008, height / 3, width / 4)
        boxes = [
            ("bottom", (length / 2, width / 2, wall / 2), (length / 2, width / 2, wall / 2)),
            ("left", (wall / 2, width / 2, height / 2), (wall / 2, width / 2, height / 2)),
            ("right", (length-wall/2, width/2, height/2), (wall/2, width/2, height/2)),
            ("front", (length/2, wall/2, height/2), (length/2-wall, wall/2, height/2)),
            ("back", (length/2, width-wall/2, height/2), (length/2-wall, wall/2, height/2)),
        ]
    else:
        boxes = [("body", (length/2, width/2, height/2), (length/2, width/2, height/2))]
    for name, pos, size in boxes:
        piece.add_geom(name=f"piece_{name}", type=mujoco.mjtGeom.mjGEOM_BOX,
                       pos=pos, size=size, rgba=[.22, .58, .81, 1])
    if obstacle:
        spec.worldbody.add_geom(name="locator", type=mujoco.mjtGeom.mjGEOM_BOX,
                                pos=[.56, -.16, .055], size=[.016, .018, .055],
                                rgba=[.88, .37, .22, 1])
    return spec.compile()
