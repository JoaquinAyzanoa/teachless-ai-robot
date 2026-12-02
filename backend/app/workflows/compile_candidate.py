"""Calculate versioned robot points from reviewed rules."""

import asyncio
import json
from graphlib import TopologicalSorter
from uuid import uuid4

from backend.app.domain.drawing import DrawingMap
from backend.app.domain.program import CorrectRule, ProgramV1
from backend.app.domain.rules import Rule
from backend.app.tools.cell import catalog, load_scene, profile, reference_program, robot_policy, scenarios
from backend.app.tools.geometry import approved_variant_mesh
from backend.app.tools.robotics.capability import assess_capability
from backend.app.tools.robotics.frames import fit_support, transform_points
from backend.app.tools.robotics.reach import home_configuration, reachable_pose
from backend.app.tools.rule_evaluator import evaluate, inputs_for
from backend.app.workflows.publish import Publication

TARGETS = {"grasp.x": "grasp", "tray_approach.z": "tray_approach"}


def calculate_fields(rules, measurements, context="Standard tray"):
    matches = {field: [] for field in TARGETS}
    for entry in rules:
        if entry["decision"]["status"] != "accept":
            continue
        rule = Rule.model_validate(entry["rule"])
        if not rule.contexts or context in rule.contexts:
            matches[rule.target].append((rule, entry))
    fields, pending = {}, []
    order = TopologicalSorter({name: set() for name in TARGETS}).static_order()
    for target in order:
        owners = matches[target]
        point = TARGETS[target]
        if len(owners) != 1:
            pending.append({"point_id": point, "target": target,
                            "reason": "missing_rule" if not owners else "conflicting_rules"})
            continue
        rule, entry = owners[0]
        try:
            fields[target] = (evaluate(rule.expr, measurements), entry)
        except (ValueError, KeyError) as error:
            pending.append({"point_id": point, "target": target,
                            "reason": "missing_input", "detail": str(error)})
    return fields, pending


def candidate(rule_set_id, geometry_revision, rule_entries, measurements, before=None):
    fields, pending = calculate_fields(rule_entries, measurements)
    if pending:
        return None, pending, {}
    l, w, h = [measurements[f"part.{field}"] for field in ("length", "width", "height")]
    grasp_x, _ = fields["grasp.x"]
    approach_z, _ = fields["tray_approach.z"]
    if not 0 <= grasp_x <= l:
        return None, [{"point_id": "grasp", "target": "grasp.x", "reason": "grasp_outside_part"}], {}
    policy = robot_policy()
    points = [
        {"point_id": "safe", "frame_id": "home", "xyz_mm": [0, 0, 0]},
        {"point_id": "tray_approach", "frame_id": "tray", "xyz_mm": [0, 0, approach_z],
         "orientation_mode": "support_down"},
        {"point_id": "grasp", "frame_id": "part", "xyz_mm": [grasp_x, w / 2, h / 2],
         "orientation_mode": "support_down"},
        {"point_id": "seat_approach", "frame_id": "seat", "xyz_mm": [0, 0, policy.fixture_retreat_mm],
         "orientation_mode": "seat_from_grasp"},
        {"point_id": "seat", "frame_id": "seat", "xyz_mm": [0, 0, 0],
         "orientation_mode": "seat_from_grasp"},
    ]
    program = ProgramV1(
        id=reference_program()["id"], revision=f"candidate-{uuid4().hex}",
        cell_version=catalog().cell_version, geometry_revision=geometry_revision,
        rule_set_id=rule_set_id, profile_id=profile().profile_id,
        part_size_mm=(l, w, h), points=points, actions=reference_program()["actions"],
    )
    old = before or measurements
    evidence = {}
    for point in program.points:
        target = next((f for f, name in TARGETS.items() if name == point.point_id), None)
        if target:
            value, applied = fields[target]
            rule = Rule.model_validate(applied["rule"])
            try:
                prior = evaluate(rule.expr, old)
            except (KeyError, ValueError):
                prior = None
            used = inputs_for(rule.expr)
            if point.point_id == "grasp":
                used |= {"part.width", "part.height"}
            evidence[point.point_id] = {
                "target": target, "previous_mm": prior, "value_mm": value,
                "entry": applied, "inputs": {name: measurements[name] for name in sorted(used)},
                "original_inputs": {name: old[name] for name in sorted(used)},
            }
        else:
            evidence[point.point_id] = {
                "reason": "Original cell reference preserved",
                "previous": point.xyz_mm, "value": point.xyz_mm,
            }
    return program, [], evidence


def reach_diagnostics(program):
    model = load_scene(cell_version=program.cell_version).compile()
    home = home_configuration(model)
    pending = {}
    for scenario in scenarios():
        resolved = transform_points(program, fit_support(scenario, program.part_size_mm), model)
        for point_id, (position, orientation) in resolved.items():
            try:
                reachable_pose(model, position, orientation, home)
            except ValueError as error:
                pending.setdefault(point_id, {"point_id": point_id, "reason": "reach",
                                             "detail": str(error), "scenarios": [],
                                             "target": next((key for key, point in TARGETS.items()
                                                             if point == point_id), None)})
                pending[point_id]["scenarios"].append(scenario.scenario_id)
    return list(pending.values())


def active_geometry(jobs, store, session_id, revision):
    with jobs.db.connect() as conn:
        return conn.execute(
            "SELECT * FROM artifacts WHERE session_id=? AND revision=? AND kind='geometry_report'",
            (session_id, revision),
        ).fetchone()


def baseline_geometry(jobs, store, session_id):
    with jobs.db.connect() as conn:
        original = conn.execute(
            """SELECT revision FROM reviews WHERE session_id=? AND kind='original_drawing'
               AND decision='accept' ORDER BY rowid DESC LIMIT 1""", (session_id,),
        ).fetchone()
    return active_geometry(jobs, store, session_id, original["revision"]) if original else None


def measurements(store, row):
    data = json.loads(store.path(row["path"]).read_bytes())
    return dict(zip(("part.length", "part.width", "part.height"), data["size_mm"], strict=True))


def approved_dimensions(jobs, store, session_id, revision, measured):
    with jobs.db.connect() as conn:
        review = conn.execute(
            """SELECT artifact_ids_json FROM reviews WHERE session_id=? AND revision=?
               AND kind='variant_drawing' AND decision='accept' ORDER BY rowid DESC LIMIT 1""",
            (session_id, revision),
        ).fetchone()
    if review is None:
        raise ValueError("Approve this variant drawing before generating the program")
    rows = {r["kind"]: r for r in (
        jobs.artifact(session_id, item) for item in json.loads(review["artifact_ids_json"])
    )}
    svg, metadata = rows["drawing"], rows["drawing_map"]
    if svg["revision"] != revision or metadata["revision"] != revision:
        raise ValueError("Drawing artifacts belong to another revision")
    layout = DrawingMap.model_validate_json(store.path(metadata["path"]).read_bytes())
    if layout.revision_id != revision:
        raise ValueError("Drawing map belongs to another revision")
    result = {}
    for dimension in layout.dimensions:
        if dimension.feature_id != "body":
            continue
        field = f"part.{dimension.parameter_id}"
        if field in measured:
            if abs(dimension.value_mm - measured[field]) > profile().cad_mm:
                raise ValueError(f"Drawing dimension disagrees with measured {field}")
            result[field] = {
                "dimension_id": dimension.dimension_id, "parameter_id": dimension.parameter_id,
                "feature_id": dimension.feature_id, "view_id": dimension.view_id,
                "value_mm": dimension.value_mm, "artifact_id": svg["id"], "mapping_id": metadata["id"],
            }
    if set(result) != set(measured):
        raise ValueError("Approved drawing is missing a measured body dimension")
    return result


async def compile_candidate(jobs, store, job):
    rule_set_id = job.payload["artifact_id"]
    row = jobs.artifact(job.session_id, rule_set_id)
    if row["kind"] != "rule_set" or row["revision"] != job.source_revision:
        raise ValueError("Rule set belongs to a different geometry revision")
    entries = json.loads(store.path(row["path"]).read_bytes())["decisions"]
    geometry = active_geometry(jobs, store, job.session_id, job.source_revision)
    if geometry is None:
        raise ValueError("No measured geometry for the approved variant")
    jobs.stage(job, "calculate_points")
    current = measurements(store, geometry)
    drawing = approved_dimensions(jobs, store, job.session_id, job.source_revision, current)
    original = baseline_geometry(jobs, store, job.session_id)
    program, pending, explanation = candidate(
        rule_set_id, job.source_revision, entries, current,
        measurements(store, original) if original else current,
    )
    checks = {}
    if program is not None:
        mesh = approved_variant_mesh(jobs, store, job.session_id, program.geometry_revision)
        if mesh is None:
            raise ValueError("Approved CAD mesh is unavailable")
        jobs.stage(job, "check_capacity")
        supports, assessment = await asyncio.to_thread(assess_capability, program, mesh)
        program = program.model_copy(update={"grasp_supports": supports, "gripper_control": "bilateral-contact"})
        for check in assessment:
            checks.setdefault(check.point_id, []).append(check.model_dump(mode="json", exclude_none=True))
        for point_id, results in checks.items():
            failures = [check for check in results if not check["passed"]]
            if failures:
                pending.append({"point_id": point_id, "reason": "capability", "checks": failures})

    def evidence_for(points, program_id=None):
        return tuple((f"calculation:{job.session_id}:{program.revision}:{p.point_id}", {
            "kind": "calculation", "session_id": job.session_id, "candidate_revision": program.revision,
            "geometry_revision": job.source_revision, "program_id": program_id, "rule_set_id": rule_set_id,
            "geometry_report_id": geometry["id"], "point": p.model_dump(mode="json"),
            "explanation": explanation[p.point_id], "drawing_dimensions": drawing,
            "policy_id": robot_policy().policy_id, "cell_version": program.cell_version,
            "capability_checks": checks.get(p.point_id, []),
        }) for p in points)

    if pending:
        blocked = {item["point_id"] for item in pending}
        return Publication(evidence=evidence_for(p for p in program.points if p.point_id in blocked) if program else (), events=(
            {"type": "CUSTOM", "name": "candidate.pending", "value": {
                "rule_set_id": rule_set_id, "revision_id": job.source_revision, "points": pending,
                **({"evidence_revision_id": program.revision} if program else {}),
                "resolved_points": [p.model_dump(mode="json") for p in (program.points if program else ())
                                    if p.point_id not in blocked],
            }},
        ))

    output = store.attempt_dir(job.id, job.attempt) / "program.json"
    output.write_text(program.model_dump_json(indent=2))
    file = store.seal(output, program.revision, "program_candidate")
    return Publication((file,), evidence=evidence_for(program.points, file.id), events=(
        {"type": "CUSTOM", "name": "candidate.ready", "value": {
            "artifact_id": file.id, "revision_id": program.revision,
            "geometry_revision": job.source_revision,
            "points": [p.model_dump(mode="json") for p in program.points],
        }},
    ))


def correct_rule(jobs, store, job):
    action = CorrectRule.model_validate(job.payload)
    row = jobs.artifact(job.session_id, action.rule_set_id)
    if row["kind"] != "rule_set" or row["revision"] != job.source_revision:
        raise ValueError("Rule set is out of date")
    with jobs.db.connect() as conn:
        latest = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name') IN
                    ('rules.reviewed','rules.corrected') ORDER BY seq DESC LIMIT 1""",
            (job.session_id,),
        ).fetchone()
        if latest is None or latest[0] != action.rule_set_id:
            raise ValueError("Rule set is out of date")
    saved = json.loads(store.path(row["path"]).read_bytes())
    for entry in saved["decisions"]:
        if entry["rule"]["target"] == action.rule.target and entry["decision"]["status"] == "accept":
            entry["decision"]["status"] = "reject"
            entry["decision"]["reason"] = f"Superseded: {action.reason}"
    saved["decisions"].append({
        "rule": action.rule.model_dump(mode="json"), "train": [], "holdout": [],
        "decision": {"rule_id": action.rule.rule_id, "rule_revision": action.rule.rule_revision,
                     "status": "accept", "reason": action.reason},
    })
    output = store.attempt_dir(job.id, job.attempt) / "corrected-set.json"
    output.write_text(json.dumps(saved))
    artifact = store.seal(output, job.source_revision, "rule_set")
    return Publication((artifact,), events=(
        {"type": "CUSTOM", "name": "rules.corrected", "value": {
            "artifact_id": artifact.id, "previous": action.rule_set_id,
            "reason": action.reason, "target": action.rule.target,
        }},
    ))
