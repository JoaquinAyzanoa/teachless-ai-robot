import asyncio
import json
from copy import deepcopy

import pytest

from backend.app.domain.program import ProgramV1
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.db import Database
from backend.app.storage.jobs import Jobs
from backend.app.storage.project_evidence import calculation
from backend.app.tools.cell import scenarios
from backend.app.tools.robotics.capability import assess_capability
from backend.app.workflows.compile_candidate import candidate, compile_candidate, reach_diagnostics
from backend.app.workflows.publish import publish
from test_grasp_binding import box_mesh


def entries():
    return [
        {"rule": {"rule_id": "center", "rule_revision": "r1", "target": "grasp.x", "frame": "part",
                  "unit": "mm", "explanation": "Centered longitudinally",
                  "expr": {"op": "scale", "factor": .5, "arg": {"op": "field", "id": "part.length"}}},
         "decision": {"status": "accept"}},
        {"rule": {"rule_id": "approach", "rule_revision": "r1", "target": "tray_approach.z",
                  "frame": "tray", "unit": "mm", "explanation": "Approach baseline",
                  "expr": {"op": "add", "left": {"op": "field", "id": "part.height"},
                           "right": {"op": "constant", "value_mm": 35}}},
         "decision": {"status": "accept"}},
    ]


def size(length=120):
    return {"part.length": length, "part.width": 40, "part.height": 16}


def test_ready_points_have_relative_frames_and_a_reproducible_derivation():
    program, pending, evidence = candidate("set", "r2", entries(), size(), size(100))
    assert pending == []
    assert evidence["grasp"]["previous_mm"] == 50
    assert evidence["grasp"]["value_mm"] == 60
    assert evidence["safe"]["previous"] == evidence["safe"]["value"]
    assert program.points[2].xyz_mm == (60, 20, 8)
    assert ProgramV1.model_validate_json(program.model_dump_json()) == program


def test_rejected_missing_and_conflicting_rules_remain_pending():
    rules = entries()
    rules[0]["decision"]["status"] = "reject"
    assert candidate("set", "r2", rules, size())[1] == [
        {"point_id": "grasp", "target": "grasp.x", "reason": "missing_rule"},
    ]
    rules = entries()
    duplicate = deepcopy(rules[0])
    duplicate["rule"]["rule_id"] = "also-center"
    assert candidate("set", "r2", [*rules, duplicate], size())[1][0]["reason"] == "conflicting_rules"


def test_reach_is_checked_for_all_eight_poses():
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    program, _, _ = candidate("set", "r2", entries(), size())
    assert reach_diagnostics(program) == []
    rules = entries()
    rules[1]["rule"]["expr"] = {"op": "constant", "value_mm": 5000}
    bad, _, _ = candidate("set", "r2", rules, size())
    errors = reach_diagnostics(bad)
    assert errors[0]["point_id"] == "tray_approach"
    assert len(errors[0]["scenarios"]) == 8


@pytest.mark.parametrize(("dimensions", "blocked"), [
    ((150, 40, 16), set()),
    ((120, 115, 16), {"gripper_aperture"}),
    ((78, 115, 16), {"gripper_aperture"}),
    ((350, 40, 16), {"pickup_footprint", "receiving_footprint"}),
])
def test_capability_uses_actual_grasp_axis_and_tray_bounds(dimensions, blocked):
    measured = dict(zip(("part.length", "part.width", "part.height"), dimensions, strict=True))
    program, _, _ = candidate("set", "r2", entries(), measured)
    _, checks = assess_capability(program, box_mesh(dimensions))
    assert len(checks) == 24
    failures = [check for check in checks if not check.passed]
    assert {check.constraint for check in failures} == blocked
    if blocked == {"gripper_aperture"}:
        assert {check.scenario_id for check in failures} == {scenario.scenario_id for scenario in scenarios()}
        assert all((check.measured_mm, check.minimum_mm, check.maximum_mm) == (115, 4, 85) for check in failures)


def test_oversized_approved_variant_records_evidence_and_never_queues_simulation(tmp_path):
    jobs = Jobs(Database(tmp_path / "session.sqlite"))
    store = ArtifactStore(tmp_path)
    revision = "oversized"
    session = jobs.create_session({"cell_version": "cell-v2"}, revision=revision)
    dimensions = (120, 115, 95)
    drawing_map = {"revision_id": revision, "width": 100, "height": 100, "dimensions": [
        {"dimension_id": name, "feature_id": "body", "parameter_id": name, "view_id": "top",
         "label": name, "value_mm": value, "hit_box": [1, 1, 1, 1], "reference_options": ["min"],
         "anchors_mm": [[0, 0, 0], [1, 0, 0]], "projected_anchors": [[0, 0], [1, 0]]}
        for name, value in zip(("length", "width", "height"), dimensions, strict=True)
    ]}
    artifacts = {}
    with jobs.db.transaction() as conn:
        for kind, content in {"geometry_report": {"size_mm": dimensions}, "drawing": "<svg/>",
                              "drawing_map": drawing_map, "mesh": box_mesh(dimensions),
                              "rule_set": {"decisions": entries()}}.items():
            path = tmp_path / kind
            path.write_text(json.dumps(content))
            artifact = store.seal(path, revision, kind)
            artifacts[kind] = artifact.id
            jobs.insert_artifact(conn, session, artifact)
        conn.execute("""INSERT INTO reviews(id,session_id,revision,kind,artifact_ids_json,decision)
                       VALUES(?,?,?,?,?,?)""", ("approved", session, revision, "variant_drawing",
                      json.dumps([artifacts[kind] for kind in ("drawing", "drawing_map", "mesh")]), "accept"))
    jobs.submit(session, "compile", "compile_candidate", {"artifact_id": artifacts["rule_set"]}, revision)
    job = jobs.claim()
    result = asyncio.run(compile_candidate(jobs, store, job))
    assert publish(jobs, job, result) == "completed"
    assert jobs.claim() is None and not result.artifacts
    event, = result.events
    assert event["name"] == "candidate.pending"
    failed, = event["value"]["points"]
    assert failed["point_id"] == "grasp" and len(failed["checks"]) == 8 and "target" not in failed
    key, payload = result.evidence[0]
    assert payload["candidate_revision"] == event["value"]["evidence_revision_id"]
    nodes, edges = calculation(key, payload)
    checks = {node: props for node, label, props in nodes if label == "CapabilityCheck"}
    assert len(checks) == 8 and all(not props["passed"] and props["maximum_mm"] == 85 for props in checks.values())
    for node in checks:
        assert (node, "CHECKS_GEOMETRY", f"part:{session}:{revision}") in edges
        assert (node, "GOVERNED_BY", f"policy:{payload['policy_id']}") in edges
