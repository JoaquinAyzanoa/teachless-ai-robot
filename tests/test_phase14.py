from copy import deepcopy

import pytest

from backend.app.domain.program import ProgramV1
from backend.app.infra.settings import ROOT
from backend.app.workflows.compile_candidate import candidate, reach_diagnostics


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
