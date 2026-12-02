import json
from pathlib import Path

from compare import compare
from import_step import mesh, read_one_solid
from inspect_shape import describe


def main():
    job = json.loads(Path("/input/manifest.json").read_text())
    solid, units = read_one_solid(Path("/input/model.step"))
    result = describe(solid)
    if Path("/input/reference.step").exists():
        original, _ = read_one_solid(Path("/input/reference.step"))
        report = compare(original, solid, job["tolerance_mm"])
        result["comparison"] = report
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
