"""Load a generated CadQuery constructor inside the isolated runner."""

import json
import runpy
from pathlib import Path

import cadquery as cq


def main():
    job = json.loads(Path("/input/manifest.json").read_text())
    script = runpy.run_path("/input/constructor.py")
    shape = script["build"](job["parameters_mm"])
    if isinstance(shape, cq.Workplane):
        solids = shape.solids().vals()
    elif isinstance(shape, cq.Shape):
        solids = shape.Solids()
    else:
        raise ValueError("build() must return a CadQuery solid or workplane")
    if len(solids) != 1 or not solids[0].isValid():
        raise ValueError("build() must produce one valid solid")
    cq.exporters.export(solids[0], "/output/model.step")


if __name__ == "__main__":
    main()
