"""Kinematic model of the local demonstration cell."""

import mujoco

from backend.app.tools.cell import CURRENT_CELL_VERSION, load_scene


def model_for(size_mm, *, obstacle=False, cell_version=CURRENT_CELL_VERSION):
    spec = load_scene(cell_version=cell_version)
    half = [value / 2000 for value in size_mm]
    piece = spec.worldbody.add_body(name="piece", mocap=True, pos=[0, 0, .1])
    piece.add_geom(name="piece_body", type=mujoco.mjtGeom.mjGEOM_BOX,
                   pos=half, size=half, rgba=[.22, .58, .81, 1])
    if obstacle:
        spec.worldbody.add_geom(name="locator", type=mujoco.mjtGeom.mjGEOM_BOX,
                                pos=[.56, -.16, .055], size=[.016, .018, .055],
                                rgba=[.88, .37, .22, 1])
    return spec.compile()
