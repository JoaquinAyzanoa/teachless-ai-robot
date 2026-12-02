import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.domain.geometry import Pose, millimetres
from backend.app.domain.revisions import PartRevision
from backend.app.domain.selection import (
    EDIT_COMMAND, NeedsReference, fixed_interval, match_features, resolve_edit,
)

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts/v1"


def raw_example(name):
    return json.loads((CONTRACTS / f"{name}.example.json").read_text())


def test_pose_round_trip():
    pose = Pose.model_validate(raw_example("pose"))
    local = Pose(parent="part", child="tcp", xyz_mm=(10, 0, 0), xyzw=(0, 0, 0, 1))
    world = pose.compose(local)
    assert world.xyz_mm == pytest.approx((100, 10, 0))
    assert pose.inverse().compose(world).xyz_mm == pytest.approx((10, 0, 0))
    with pytest.raises(ValueError, match="Intermediate"):
        local.compose(pose)
    with pytest.raises(ValidationError, match="unit norm"):
        Pose.model_validate(dict(raw_example("pose"), xyzw=[0, 0, 0, 0]))


def test_semantic_selection_only_changes_left_hole():
    revision = PartRevision.model_validate(raw_example("part-revision"))
    edit = EDIT_COMMAND.validate_python(raw_example("edit-command"))
    assert resolve_edit(edit, revision) == (10, "left-axis")
    assert revision.features[1].parameters_mm["diameter"] == 8
    with pytest.raises(ValueError, match="another revision"):
        resolve_edit(edit.model_copy(update={"revision_id": "r0"}), revision)
    with pytest.raises(ValueError, match="Reference does not belong"):
        resolve_edit(edit.model_copy(update={"reference_id": "mid"}), revision)
    assert match_features(revision.features[0].signature, revision.features, .1) == ("hole-left",)


def test_fixed_reference_required_and_preserved():
    revision = PartRevision.model_validate(raw_example("part-revision"))
    edit = EDIT_COMMAND.validate_python(dict(
        raw_example("edit-command"), feature_id="body", parameter_id="length",
        amount_mm=millimetres(2, "cm"), reference_id=None,
    ))
    with pytest.raises(NeedsReference) as error:
        resolve_edit(edit, revision)
    assert error.value.candidates == ("left", "mid")
    assert resolve_edit(edit.model_copy(update={"reference_id": "left"}), revision) == (120, "left")
    assert fixed_interval(0, 100, 120, "min") == (0, 120)
    assert fixed_interval(0, 100, 120, "center") == (-10, 110)


def test_unknown_operation_rejected():
    with pytest.raises(ValidationError):
        EDIT_COMMAND.validate_python(dict(raw_example("edit-command"), operation="multiply"))


def test_finite_values_cannot_overflow_into_invalid_length():
    raw = raw_example("part-revision")
    raw["features"][0]["parameters_mm"]["diameter"] = 1e308
    revision = PartRevision.model_validate(raw)
    edit = EDIT_COMMAND.validate_python(dict(raw_example("edit-command"), amount_mm=1e308))
    with pytest.raises(ValueError, match="finite and positive"):
        resolve_edit(edit, revision)


def test_duplicate_matching_dimensions_require_clarification():
    raw = raw_example("part-revision")
    raw["dimensions"].append(dict(raw["dimensions"][0], dimension_id="d4"))
    revision = PartRevision.model_validate(raw)
    edit = EDIT_COMMAND.validate_python(raw_example("edit-command"))
    with pytest.raises(ValueError, match="exactly one"):
        resolve_edit(edit, revision)
    assert resolve_edit(edit.model_copy(update={"dimension_id": "d4"}), revision) == (10, "left-axis")
