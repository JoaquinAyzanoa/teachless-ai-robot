import json
from pathlib import Path

import cadquery as cq

from compare import compare
from import_step import mesh, read_one_solid
from inspect_shape import describe


def revised_pocket(original, edit):
    def box(bounds):
        low, high = bounds
        return cq.Solid.makeBox(*(b - a for a, b in zip(low, high, strict=True)), cq.Vector(*low))

    prior, target = box(edit["before"]), box(edit["after"])
    if original.intersect(prior).Volume() > 1e-5:
        raise ValueError("The source pocket does not match the approved drawing")
    filled = original.fuse(prior).clean()
    if abs(filled.intersect(target).Volume() - target.Volume()) > 1e-5:
        raise ValueError("The enlarged pocket would cross another feature or the part boundary")
    expected = filled.cut(target).clean().Solids()
    if len(expected) != 1 or not expected[0].isValid():
        raise ValueError("The pocket change would not leave one valid solid")
    return expected[0]


def main():
    job = json.loads(Path("/input/manifest.json").read_text())
    solid, units = read_one_solid(Path("/input/model.step"))
    result = describe(solid, sketch=job.get("sketch", False))
    if Path("/input/reference.step").exists():
        original, _ = read_one_solid(Path("/input/reference.step"))
        pocket_edit = job.get("pocket_edit")
        try:
            expected = revised_pocket(original, pocket_edit) if pocket_edit else original
        except ValueError as error:
            Path("/output/report.json").write_text(json.dumps({"error": str(error)}))
            return
        report = compare(expected, solid, job["tolerance_mm"])
        result["comparison"] = report
        if not pocket_edit:
            (Path("/output") / "original-mesh.json").write_text(json.dumps({
                "schema_version": "mesh.v1", "revision_id": job["revision_id"],
                "bounds_mm": describe(original)["bounds_mm"], **mesh(original, .2),
            }, allow_nan=False))
    result["step_units"] = units
    (Path("/output") / "report.json").write_text(json.dumps(result, allow_nan=False))
    (Path("/output") / "mesh.json").write_text(json.dumps({
        "schema_version": "mesh.v1", "revision_id": job["revision_id"],
        "bounds_mm": result["bounds_mm"], **mesh(solid, .2),
    }, allow_nan=False))


if __name__ == "__main__":
    main()
