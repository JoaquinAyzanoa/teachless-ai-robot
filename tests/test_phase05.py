import itertools
import json

import mujoco
import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.api.main import app
from backend.app.domain.geometry import Pose
from backend.app.infra.settings import ROOT
from backend.app.tools.cell import PartBinding, catalog, frames, load_scene, profile, scenarios
from backend.app.tools.robotics.frames import fit_support, rotated_bounds


def test_catalog_is_validated_and_resolves_one_executable_program(tmp_path, monkeypatch):
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    client = TestClient(app)
    assert len(client.get("/api/v1/catalog").json()["robots"]) == 2
    contexts = []
    for robot, program in (("arm-a", "load-a"), ("arm-a", "transfer-a"), ("arm-b", "load-b")):
        result = client.post("/api/v1/sessions", json={"robot_id": robot, "program_id": program})
        assert result.status_code == 201
        contexts.append(result.json()["context"])
    assert len({c["program_id"] for c in contexts}) == 3
    assert {c["reference_program_id"] for c in contexts} == {catalog().program_id}
    assert len({c["cell_version"] for c in contexts}) == 1
    assert client.post("/api/v1/sessions", json={
        "robot_id": "arm-a", "program_id": "load-b",
    }).status_code == 422


def test_scenario_support_and_transform_for_both_trays():
    locations = frames("cell-v1")
    nominal = (50, 20, 8)
    edited = (60, 20, 8)
    assert profile().clearance_mm == 5
    assert len(scenarios("cell-v1")) == 8
    for scenario in scenarios("cell-v1"):
        world = locations[scenario.pose.parent].compose(scenario.pose)
        corners = np.asarray([
            world.apply(p) for p in itertools.product((0, 100), (0, 40), (0, 16))
        ])
        assert min(corners[:, 2]) == pytest.approx(24)
        assert np.all(corners[:, 0] >= 260)
        assert np.all(corners[:, 0] <= 580)
        assert np.all(corners[:, 1] >= -380)
        assert np.all(corners[:, 1] <= -20)
        shift = np.asarray(world.apply(edited)) - world.apply(nominal)
        expected = (0, 10, 0) if scenario.orientation == "base90" else (10, 0, 0)
        assert shift == pytest.approx(expected)


def test_current_pickup_poses_share_a_tray_and_keep_the_requested_center():
    locations = frames()
    separation = np.subtract(locations["tray-A"].xyz_mm, locations["tray-B"].xyz_mm)
    assert np.linalg.norm(separation) == 20
    size = (120, 40, 16)
    for position in ("A", "B"):
        cases = [scenario for scenario in scenarios() if scenario.tray_position == position]
        assert [scenario.yaw_deg for scenario in cases] == [-8, -4, 4, 8]
        for scenario in cases:
            fitted = fit_support(scenario, size)
            low, high = rotated_bounds(fitted.pose.rotation, size)
            assert (low + high)[:2] / 2 + fitted.pose.xyz_mm[:2] == pytest.approx([0, 0])
            assert low[2] + fitted.pose.xyz_mm[2] == pytest.approx(0)


def test_reference_mjcf_compiles():
    vendor = ROOT / "data/menagerie"
    if not (vendor / "revision").exists():
        pytest.skip("Run scripts/setup-models for the reference model assets")
    model = load_scene(vendor).compile()
    assert model.njnt >= 6
    assert model.nmesh > 0
    assert mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "robot/gripper/pinch") >= 0


def test_binding_invalidated_when_revisions_or_faces_change():
    binding = PartBinding(
        revision_id="r1", support_faces=("bottom",), grasp_faces=("left", "right"),
        part_frame=Pose(parent="model", child="part", xyz_mm=(0, 0, 0), xyzw=(0, 0, 0, 1)),
        confirmed=True,
    )
    assert binding.valid_for("r1", {"bottom", "left", "right"})
    assert not binding.valid_for("r2", {"bottom", "left", "right"})
    assert not binding.valid_for("r1", {"bottom", "left"})


def test_history_has_disjoint_examples_and_independent_dimensions():
    history = ROOT / "fixtures/history"
    train, holdout = [
        [json.loads(p.read_bytes()) for p in sorted((history / split).glob("*.json"))]
        for split in ("train", "holdout")
    ]
    assert {r["program_id"] for r in train}.isdisjoint(r["program_id"] for r in holdout)
    assert len({r["measurements"]["part.length"] for r in train if r["measurements"]["part.height"] == 16}) == 3
    assert len({r["measurements"]["part.height"] for r in train if r["measurements"]["part.length"] == 100}) == 3
    assert any(r["context"] == "Tall locator installed" for r in train)
