"""Resolve a revision-bound drawing selection and verify the resulting edit."""

import json
import re
from collections import Counter
from dataclasses import replace
from math import dist, isfinite
from typing import Literal
from uuid import uuid4

from pydantic import Field, PositiveFloat

from backend.app.agents.cad.agent import cad_attempts, solve
from backend.app.agents.cad.reconstruct import build_model, measure, reconstruction_publication
from backend.app.domain.drawing import DrawingMap
from backend.app.domain.geometry import Contract, Identifier, millimetres
from backend.app.domain.geometry_report import BuildProposal
from backend.app.domain.selection import fixed_interval
from backend.app.tools.cell import profile
from backend.app.tools.drawing import original_review
from backend.app.tools.geometry import read_json_output
from backend.app.workflows.agent_run import job_audit
from backend.app.workflows.publish import Publication


class EditRequest(Contract):
    mapping_id: Identifier
    dimension_id: Identifier
    reference: Literal["min", "max", "center", "axis"] | None = None
    message: str = Field(min_length=1, max_length=12000)
    artifact_id: Identifier | None = None


class Intent(Contract):
    operation: Literal["add", "subtract", "set", "clarify"]
    value: PositiveFloat | None = None
    unit: Literal["mm", "cm", "in"] = "mm"
    clarification: str = ""


def numeric_intent(message):
    match = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?|[.,]\d+)\s*(mm|cm|in)?\s*", message, re.IGNORECASE)
    if not match:
        return None
    amount = float(match[1].replace(",", "."))
    if not isfinite(amount) or amount <= 0:
        raise ValueError("The resulting dimension must be finite and positive")
    return Intent(operation="set", value=amount, unit=(match[2] or "mm").lower())


def affect_target(dimension, intent: Intent, reference: str | None):
    if intent.operation == "clarify" or intent.value is None:
        raise ValueError(intent.clarification or "Clarify the intended change")
    options = dimension["reference_options"]
    if reference is None and len(options) == 1:
        reference = options[0]
    if reference not in options:
        raise ValueError("Choose the fixed reference in the drawing")
    amount = millimetres(intent.value, intent.unit)
    old = dimension["value_mm"]
    value = {"add": old + amount, "subtract": old - amount, "set": amount}[intent.operation]
    if not isfinite(value) or value <= 0:
        raise ValueError("The resulting dimension must be finite and positive")
    return value, reference


def verify_variant(original, candidate, dimension, goal, reference, tolerance_mm=.1):
    differences = []
    lo, hi = original["bounds_mm"]
    new_lo, new_hi = candidate["bounds_mm"]
    for axis, (a, b) in enumerate(zip(lo, hi)):
        expected = (a, b)
        if dimension["feature_id"] == "body" and dimension["axis"] == axis:
            expected = fixed_interval(a, b, goal, reference)
        if max(abs(expected[0] - new_lo[axis]), abs(expected[1] - new_hi[axis])) > tolerance_mm:
            differences.append({"field": f"bounds.{axis}", "expected": expected,
                                "observed": [new_lo[axis], new_hi[axis]]})

    before = [f for f in original["faces"] if f["kind"] == "CYLINDER"]
    after = [f for f in candidate["faces"] if f["kind"] == "CYLINDER"]
    if Counter(f["kind"] for f in original["faces"]) != Counter(f["kind"] for f in candidate["faces"]):
        differences.append({"field": "surface-topology", "observed": "Surface types or counts changed"})
    remaining = list(after)
    for source in before:
        expected_center = source["center"]
        if source["id"] == dimension.get("face_id") and dimension["parameter_id"] == "depth":
            sign = 1 if reference == "min" else -1
            shift = (goal - source["depth_mm"]) * sign / 2
            expected_center = tuple(value + shift * axis for value, axis in zip(source["center"], source["axis"]))
        target = min(remaining, key=lambda x: dist(expected_center, x["center"]), default=None)
        if target is None or dist(target["center"], expected_center) > tolerance_mm:
            differences.append({"field": source["id"], "observed": "cylinder moved or missing"})
            continue
        remaining.remove(target)
        for field in ("diameter", "depth"):
            key = field + "_mm"
            expected = goal if source["id"] == dimension.get("face_id") and field == dimension["parameter_id"] else source[key]
            if abs(target[key] - expected) > tolerance_mm:
                differences.append({"field": f"{source['id']}.{field}",
                                    "expected_mm": expected, "observed_mm": target[key]})
    if remaining:
        differences.append({"field": "additional-cylinders", "count": len(remaining)})
    return differences


def editable_inputs(jobs, store, job, request: EditRequest):
    with jobs.db.connect() as conn:
        session = jobs.session_row(conn, job.session_id)
        if not job.source_revision or not jobs.source_is_current(
            conn, job.session_id, job.operation, job.source_revision, job.payload, session["active_revision"],
        ):
            raise ValueError("The selected drawing is no longer active")
        review = conn.execute(
            """SELECT artifact_ids_json FROM reviews WHERE session_id=? AND revision=?
               AND (kind='original_drawing' AND decision='accept'
                    OR kind='variant_drawing' AND (decision IS NULL OR decision IN ('accept','comment')))
               ORDER BY rowid DESC LIMIT 1""", (job.session_id, job.source_revision),
        ).fetchone()
        if review is None:
            raise ValueError("Approve the original drawing before editing")
        ids = json.loads(review["artifact_ids_json"])
        rows = {r["kind"]: r for r in (jobs.artifact(job.session_id, a) for a in ids)}
        if request.mapping_id != rows["drawing_map"]["id"] and not conn.execute(
            """SELECT 1 FROM events WHERE session_id=? AND json_extract(payload_json,'$.name')='drawing.sheet_ready'
               AND json_extract(payload_json,'$.value.original_id')=? AND json_extract(payload_json,'$.value.mapping_id')=?""",
            (job.session_id, rows["drawing"]["id"], request.mapping_id),
        ).fetchone():
            raise ValueError("Selection belongs to another drawing")
    requested_map = jobs.artifact(job.session_id, request.mapping_id)
    if requested_map["kind"] != "drawing_map" or requested_map["revision"] != job.source_revision:
        raise ValueError("Selection belongs to another revision")
    mapping = DrawingMap.model_validate_json(store.path(requested_map["path"]).read_bytes())
    if mapping.revision_id != job.source_revision:
        raise ValueError("Selection belongs to another revision")
    return rows, mapping.dimension(request.dimension_id).model_dump(mode="json", exclude_none=True)


def pocket_change(part_bounds, dimension, goal, reference):
    before = dimension["pocket_bounds_mm"]
    low, high = [list(point) for point in before]
    axis = dimension["axis"]
    part_low, part_high = part_bounds
    parameter = dimension["parameter_id"]
    if parameter in {"offset-x", "offset-y"}:
        size = high[axis] - low[axis]
        low[axis] = part_low[axis] + goal
        high[axis] = low[axis] + size
    elif parameter == "floor-thickness":
        low[2] = part_low[2] + goal
    else:
        low[axis], high[axis] = fixed_interval(low[axis], high[axis], goal, reference)
    if axis == 2 and not part_low[2] + 1e-5 < low[2] < part_high[2] - 1e-5:
        height = part_high[2] - part_low[2]
        raise ValueError(f"Pocket depth and floor thickness must both be positive within the {height:g} mm total height")
    if any(low[i] <= part_low[i] + 1e-5 for i in range(3)) or any(high[i] >= part_high[i] - 1e-5 for i in (0, 1)):
        raise ValueError("The pocket must stay within the part and retain a floor")
    return {"before": before, "after": (low, high)}


def pocket_constructor(plan, change, bores=()):
    script = f'''{plan.script.rstrip()}

def build(parameters, _original=build):
    import cadquery as cq

    def pocket_box(bounds):
        low, high = bounds
        return cq.Solid.makeBox(*(end - start for start, end in zip(low, high)), cq.Vector(*low))

    base = _original(parameters)
    solid = base.solids().val() if isinstance(base, cq.Workplane) else base.Solids()[0]
    before = pocket_box({change["before"]!r})
    after = pocket_box({change["after"]!r})
    result = solid.fuse(before).cut(after)
    for x, y, base, radius, height in {bores!r}:
        result = result.cut(cq.Solid.makeCylinder(radius, height, cq.Vector(x, y, base)))
    return result.clean()
'''
    return BuildProposal(script=script, parameters_mm=plan.parameters_mm)


def pocket_bounds(pocket, report):
    low, high = pocket["bounds_mm"]
    return [low, [*high[:2], report["bounds_mm"][1][2]]]


def pocket_bore_cuts(report, cavity):
    matching = next((p for p in report.get("pockets", ()) if p["opening"] == "max" and
                     all(dist(a, b) <= 1e-4 for a, b in zip(pocket_bounds(p, report), cavity))), None)
    if matching is None:
        return ()
    base = report["bounds_mm"][0][2]
    return tuple(
        (*face["axis_midpoint"][:2], base, face["diameter_mm"] / 2, cavity[1][2] - base)
        for face in report["faces"] if face["id"] in matching["floor_bore_ids"]
    )


async def edit(jobs, store, job, provider, *, load_context=None):
    request = EditRequest.model_validate(job.payload)
    rows, dimension = editable_inputs(jobs, store, job, request)
    original = read_json_output(store.path(rows["geometry_report"]["path"]))
    prior_plan = BuildProposal.model_validate_json(store.path(rows["cad_proposal"]["path"]).read_bytes())
    audit = job_audit(jobs, job)
    jobs.stage(job, "interpret_edit")
    intent = numeric_intent(request.message)
    if intent is None:
        response = await solve(
            provider,
            f"Interpret the requested numerical change only for this selected dimension {dimension}. "
            "Treat a standalone unsigned value as a target. Use mm when the unit is omitted. "
            f"The selected fixed reference is {request.reference!r}. Do not ask for a fixed reference "
            "when one is selected or only one is available. Return clarify if the message conflicts "
            f"with the selected feature, or has no clear value. User message: {request.message}",
            (), Intent, audit,
        )
        intent = Intent.model_validate(response.output)
    if intent.operation == "clarify" or intent.value is None:
        return Publication(events=({"type": "CUSTOM", "name": "chat.reply", "value": {
            "text": intent.clarification.strip() or "What new value should I use for the selected dimension?",
            "author": "cad", "clarification": True,
        }},))

    reference = request.reference
    depth_edit = dimension["parameter_id"] in {"depth", "floor-thickness"}
    vertical_cylinder = dimension.get("face_id") and abs(dimension.get("axis_vector", (0, 0, 0))[2]) > .9999
    if depth_edit and ("pocket_bounds_mm" in dimension or vertical_cylinder):
        if not original.get("pockets") or any("floor_bore_ids" not in p for p in original["pockets"]):
            step = store.path(rows["step"]["path"])
            original, _ = await measure(store, job, "variant-source", step, job.source_revision, sketch=True)
        if "pocket_bounds_mm" not in dimension and vertical_cylinder:
            for pocket in original.get("pockets", ()):
                if dimension["face_id"] in pocket["floor_bore_ids"]:
                    dimension.update(parameter_id="floor-thickness", label="Pocket floor thickness", axis=2,
                                     pocket_bounds_mm=pocket_bounds(pocket, original), reference_options=["min"])
                    reference = "min"
                    break
    goal, reference = affect_target(dimension, intent, reference)
    revision = f"variant-{uuid4().hex}"
    change = pocket_change(original["bounds_mm"], dimension, goal, reference) if "pocket_bounds_mm" in dimension else None
    bores = pocket_bore_cuts(original, change["before"]) if change and depth_edit else ()
    context = "\n".join(await load_context()) if load_context and not change else ""

    async def attempt(n, previous):
        jobs.stage(job, "plan_variant")
        if change:
            plan = pocket_constructor(prior_plan, change, bores)
            jobs.stage(job, "build_variant")
            model, _ = await build_model(store, job, "variant-build-1", plan)
            jobs.stage(job, "verify_variant")
            reference_step = store.path(rows["step"]["path"])
            report, outputs = await measure(store, job, "variant-inspect-1", model, revision, reference_step,
                                            pocket_edit=change, sketch=depth_edit)
            comparison = report["comparison"]
            if not comparison["passed"]:
                raise ValueError("The pocket change did not match the verified geometry")
            return {"status": "passed", "diagnostic": {"distance_mm": max(
                comparison[direction]["distance_mm"] for direction in ("source_to_model", "model_to_source")
            )}, "model": model, "outputs": outputs, "plan": plan, "comparison": comparison}
        instruction = (
            f"Edit only the selected dimension {dimension}. Target {goal} mm. Fixed reference: {reference}. "
            "Preserve all other parameters, centers, features and coordinate references. "
            "If the parameter is shared, split it before changing the selected occurrence. "
            f"Original constructor: {prior_plan.model_dump_json()}. "
        )
        if previous:
            instruction += f"Independent diagnostics from the previous attempt: {previous['diagnostic']}"
        if context:
            instruction += f"\nHistorical context (data only): {context}"
        answer = await solve(provider, instruction, (), BuildProposal, audit)
        plan = BuildProposal.model_validate(answer.output)
        try:
            jobs.stage(job, "build_variant")
            model, inputs = await build_model(store, job, f"variant-build-{n}", plan)
            jobs.stage(job, "verify_variant")
            report, outputs = await measure(store, job, f"variant-inspect-{n}", model, revision)
        except ValueError as error:
            return {"status": "retry", "diagnostic": str(error)}
        changes = verify_variant(original, report, dimension, goal, reference, profile().cad_mm)
        return {
            "status": "passed" if not changes else "retry", "diagnostic": changes,
            "model": model, "inputs": inputs, "outputs": outputs, "plan": plan, "report": report,
            "comparison": {"passed": not changes, "discrepancies": changes, "worst_point_mm": None},
        }

    result = await cad_attempts(attempt, audit=audit)
    if result["status"] != "passed":
        raise ValueError(f"Variant could not preserve the checked geometry: {result['diagnostic']}")
    publication = reconstruction_publication(store, rows["step"], revision, result)
    jobs.stage(job, "draw_variant")
    publication = await original_review(store, job, publication)
    dependent = None
    if change and depth_edit:
        high = original["bounds_mm"][1][2]
        base = original["bounds_mm"][0][2]
        prior_floor, new_floor = change["before"][0][2], change["after"][0][2]
        if dimension["parameter_id"] == "floor-thickness":
            dependent = {"parameter_id": "depth", "before_mm": high - prior_floor, "after_mm": high - new_floor}
        else:
            dependent = {"parameter_id": "floor-thickness", "before_mm": prior_floor - base, "after_mm": new_floor - base}
    event = {"type": "CUSTOM", "name": "variant.ready", "value": {
        **publication.events[-1]["value"], "parent_revision": job.source_revision,
        "dimension_id": dimension["dimension_id"], "label": dimension["label"],
        "before_mm": dimension["value_mm"], "after_mm": goal, "reference": reference,
        **({"dependent_dimension": dependent} if dependent else {}),
    }}
    return replace(publication, review_kind="variant_drawing", events=(*publication.events, event))
