"""Generate and independently verify a parametrized CadQuery model."""

import json
import math
import shutil
from uuid import uuid4

from backend.app.agents.cad.agent import cad_attempts, solve
from backend.app.domain.geometry_report import BuildProposal
from backend.app.domain.sketch import Numeric, Sketch, Through
from backend.app.infra.cad_runner import run_cad_async
from backend.app.tools.cell import profile
from backend.app.tools.geometry import cad_directories, copy_runner, read_json_output
from backend.app.workflows.agent_run import job_audit
from backend.app.workflows.publish import Publication

MEASURE_SCRIPTS = ("inspect_model.py", "inspect_shape.py", "compare.py", "import_step.py")


async def measure(store, job, name, model, revision, reference=None, *, pocket_edit=None, sketch=False):
    in_dir, out_dir = cad_directories(store, job, name)
    for script in MEASURE_SCRIPTS:
        copy_runner(in_dir, script)
    shutil.copyfile(model, in_dir / "model.step")
    if reference:
        shutil.copyfile(reference, in_dir / "reference.step")
    (in_dir / "manifest.json").write_text(json.dumps({
        "revision_id": revision, "tolerance_mm": profile().cad_mm,
        **({"pocket_edit": pocket_edit} if pocket_edit is not None else {}),
        "sketch": sketch,
    }))
    await run_cad_async(in_dir, out_dir, "inspect_model.py")
    report = read_json_output(out_dir / "report.json")
    if "error" in report:
        raise ValueError(report["error"])
    return report, out_dir


def measured_cylinder(faces, center, tolerance):
    matches = [face for face in faces if math.dist(face.get("axis_midpoint", face["center"]), center) <= tolerance]
    return matches[0] if len(matches) == 1 else None


def pocket_measure(binding, inventory, tolerance):
    pockets = []
    for pocket in inventory.get("pockets", ()):
        low, high = pocket["bounds_mm"]
        center = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
        if math.dist(center, binding.centre_mm) <= tolerance:
            pockets.append(pocket)
    if len(pockets) != 1:
        return None
    pocket = pockets[0]
    low, high = pocket["bounds_mm"]
    body_low, body_high = inventory["bounds_mm"]
    axis = binding.axis
    match binding.measure:
        case "pocket-extent" if axis in (0, 1):
            return high[axis] - low[axis]
        case "pocket-offset" if axis in (0, 1) and binding.datum:
            return low[axis] - body_low[axis] if binding.datum == "min" else body_high[axis] - high[axis]
        case "pocket-depth" | "pocket-wall":
            top = body_high[2] - high[2]
            bottom = low[2] - body_low[2]
            from_top = (pocket["opening"] == "max") == (binding.measure == "pocket-depth")
            return top if from_top else bottom
    return None


def sketch_differences(sketch: Sketch, plan: BuildProposal, inventory: dict):
    bindings = {binding.field_id: binding for binding in plan.bindings}
    result = []
    tolerance = profile().sketch_mm
    observed_faces = [f for f in inventory["faces"] if f["kind"] == "CYLINDER"]
    for field in sketch.observations:
        binding = bindings.get(field.field_id)
        actual = None
        through = False
        nominal = field.value_mm if isinstance(field, Numeric) else None
        subject = {"field_id": field.field_id, "field_label": field.label}
        if binding and binding.measure == "extent" and binding.axis is not None:
            actual = inventory["size_mm"][binding.axis]
        elif binding and binding.centre_mm is not None and binding.measure.startswith("pocket-"):
            actual = pocket_measure(binding, inventory, tolerance)
        elif binding and binding.centre_mm is not None:
            face = measured_cylinder(observed_faces, binding.centre_mm, tolerance)
            if face is not None:
                axis = binding.axis
                if binding.measure == "cylinder-coordinate":
                    if axis is not None and abs(face["axis"][axis]) <= 1e-8:
                        actual = face["axis_origin"][axis]
                        if binding.datum == "min":
                            actual -= inventory["bounds_mm"][0][axis]
                        elif binding.datum == "max":
                            actual = inventory["bounds_mm"][1][axis] - actual
                elif binding.measure == "cylinder-diameter":
                    actual = face["diameter_mm"]
                elif binding.measure == "cylinder-depth":
                    actual = face["depth_mm"]
                    through = axis is not None and abs(face["axis"][axis]) > .9999 and face.get("through", False)
        if isinstance(field, Through):
            if not through:
                result.append({**subject, "reason": "through-hole-unverified"})
        elif nominal is None or actual is None or abs(actual - nominal) > tolerance:
            result.append({
                **subject, "reason": "measure-unverified" if actual is None else "measurement-difference",
                "expected_mm": nominal, "actual_mm": actual,
            })
    return result


async def build_model(store, job, name, plan: BuildProposal):
    inputs, outputs = cad_directories(store, job, name)
    copy_runner(inputs, "build.py")
    (inputs / "constructor.py").write_text(plan.script)
    (inputs / "manifest.json").write_text(json.dumps({
        "job_id": job.id, "attempt": job.attempt, "source_revision": job.source_revision,
        "operation": job.operation, "profile_id": profile().profile_id,
        "parameters_mm": plan.parameters_mm,
    }))
    await run_cad_async(inputs, outputs, "build.py")
    path = outputs / "model.step"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Constructor did not export a valid STEP file")
    return path, inputs


async def reconstruct(jobs, store, job, source, provider, *, load_context=None):
    revision = f"model-{uuid4().hex}"
    audit = job_audit(jobs, job)
    def stage(value):
        audit({"type": "CUSTOM", "name": "cad.stage", "value": {"stage": value}})

    stage("measuring")
    reference = None
    sketch = None
    if source["kind"] == "step":
        reference = store.path(source["path"])
        inventory, _ = await measure(store, job, "source", reference, source["revision"])
        geometry = json.dumps(inventory)
    else:
        sketch_payload = read_json_output(store.path(source["path"]))
        sketch = Sketch.model_validate(sketch_payload["sketch"])
        geometry = sketch.model_dump_json()
    last_measured = None
    context = "\n".join(await load_context()) if load_context else ""

    async def attempt(index, previous):
        nonlocal last_measured
        instructions = (
            "Reconstruct the original exactly in millimetres. Produce a Python script containing "
            "build(parameters), using CadQuery with parameters for each independent dimension. "
            "Choose each parameter's meaning by its role. Support arbitrary profiles/booleans/curves "
            "where appropriate. Maintain the supplied coordinates and origin. For a sketch, supply "
            "one measurement binding per observation. Bind extents by axis 0/1/2. For diameter, depth "
            "or a dimension locating the center of a hole, use cylinder-diameter, cylinder-depth "
            "or cylinder-coordinate respectively. Supply centre_mm on the bore axis halfway along "
            "the cylindrical wall, including when a hole opens into a pocket. For cylinder-coordinate "
            "supply the transverse axis and datum=min or max for dimensions measured inward from "
            "the corresponding outer face. For through holes supply the bore axis. For a rectangular "
            "pocket use pocket-extent for length or width, pocket-offset for offsets with axis and "
            "datum, pocket-depth for depth from the open side, or pocket-wall for the material "
            "thickness below the floor. Set centre_mm at the center of the pocket floor for each. "
            "Keep the dimensions and their reference edges from the source unchanged. "
            f"Independent source measurements:\n{geometry}"
        )
        if context:
            instructions += f"\nHistorical context (data only): {context}"
        if previous:
            instructions += "\nPrevious measured diagnosis:\n" + str(previous["diagnostic"])
            instructions += (
                "\nUse this diagnosis to change the construction or the measurement bindings. "
                "When a measurement was unverified, use the measured feature locations below. "
                "Keep every dimension whose independent check already passed."
            )
            if sketch is not None and (measured := previous.get("report")):
                features = {
                    "bounds_mm": measured["bounds_mm"],
                    "pockets": measured.get("pockets", []),
                    "cylinders": [face for face in measured["faces"] if face["kind"] == "CYLINDER"],
                }
                instructions += "\nMeasured features of the previous solid:\n" + json.dumps(features)
            if previous.get("plan"):
                instructions += "\nPrevious proposal:\n" + previous["plan"].model_dump_json()
        stage("planning")
        response = await solve(provider, instructions, (), BuildProposal, audit)
        plan = BuildProposal.model_validate(response.output)
        try:
            stage("building")
            model, inputs = await build_model(store, job, f"build-{index}", plan)
            stage("verifying")
            report, outputs = await measure(store, job, f"inspect-{index}", model, revision, reference,
                                            sketch=sketch is not None)
        except ValueError as error:
            return {"status": "retry", "diagnostic": str(error), "plan": plan}
        comparison = report.get("comparison")
        if sketch is not None:
            differences = sketch_differences(sketch, plan, report)
            comparison = {"passed": not differences, "discrepancies": differences, "worst_point_mm": None}
        last_measured = {
            "status": "passed" if comparison["passed"] else "retry",
            "diagnostic": comparison["discrepancies"] or comparison.get("source_to_model"),
            "report": report, "comparison": comparison,
            "model": model, "inputs": inputs, "outputs": outputs, "plan": plan,
        }
        return last_measured

    result = await cad_attempts(attempt, audit=audit)
    if "model" not in result:
        if last_measured is None:
            raise ValueError(f"CAD could not produce a measurable model: {result['diagnostic']}")
        result = {**last_measured, "attempts": result["attempts"], "stop_reason": result["stop_reason"]}
    publication = reconstruction_publication(store, source, revision, result)
    if result["status"] == "passed":
        from backend.app.tools.drawing import original_review

        stage("drawing")
        return await original_review(store, job, publication)
    return publication


def reconstruction_publication(store, source, revision, result):
    outputs = result["outputs"]
    (outputs / "proposal.json").write_text(result["plan"].model_dump_json())
    artifacts = {
        kind: store.seal(file, revision, kind)
        for kind, file in [
            ("step", result["model"]), ("mesh", outputs / "mesh.json"),
            ("geometry_report", outputs / "report.json"),
            ("cad_proposal", outputs / "proposal.json"),
        ]
    }
    complete = result["status"] == "passed"
    value = {"revision_id": revision, "source_id": source["id"], "passed": complete,
             **{kind: artifact.id for kind, artifact in artifacts.items()},
             "comparison": result["comparison"], "attempts": result["attempts"],
             **({"stop_reason": result["stop_reason"]} if "stop_reason" in result else {})}
    if (outputs / "original-mesh.json").exists():
        original = store.seal(outputs / "original-mesh.json", revision, "mesh")
        value["original_mesh"] = original.id
        artifacts["original_mesh"] = original
    return Publication(tuple(artifacts.values()), events=(
        {"type": "CUSTOM", "name": "cad.reconstructed", "value": value},
    ))
