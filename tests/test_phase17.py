import mujoco
import pytest

from backend.app.infra.settings import ROOT
from backend.app.tools.cell import robot_policy, scenarios
from backend.app.tools.robotics.clearance import Clearance, signed_distance_mm
from backend.app.tools.robotics.frames import fit_support, transform_points
from backend.app.tools.robotics.grasp_binding import propose_grasps
from backend.app.tools.robotics.motion_checks import MotionChecks
from backend.app.tools.robotics.scenario import IntervalClearance, run_scenario
from backend.app.tools.robotics.scene import model_for
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.reference_playback import reference_rules
from test_grasp_binding import box_mesh


def test_signed_distance_and_collision_between_safe_endpoints():
    model = mujoco.MjModel.from_xml_string("""
        <mujoco><worldbody><geom name="obstacle" type="box" size=".003 .003 .003"/>
        <body name="piece" mocap="true"><geom name="piece_test" type="box" size=".003 .003 .003"/></body>
        </worldbody></mujoco>
    """)
    data = mujoco.MjData(model)
    checker = Clearance(model, 5)
    for position_mm, expected in ((10.9, "insufficient clearance"), (11.1, None)):
        data.mocap_pos[0] = [position_mm / 1000, 0, 0]
        mujoco.mj_forward(model, data)
        distance, _ = signed_distance_mm(model, data, 0, 1)
        assert distance == pytest.approx(position_mm - 6, abs=.001)
        report = checker(data, {"mode": "tray", "step": "move", "t": 0.0})
        assert (report and report["reason"]) == expected

    interval = IntervalClearance(model)
    for idx, pos in enumerate((-20, 20)):
        data.mocap_pos[0] = [pos / 1000, 0, 0]
        mujoco.mj_forward(model, data)
        assert checker(data, {"mode": "tray", "step": "move", "t": idx}) is None
        failure = interval(data, {"qpos": [], "piece_mm": [pos, 0, 0], "piece_xyzw": [0, 0, 0, 1],
                                  "mode": "tray", "step": "move", "t": idx})
    assert failure["geometries"] == ["obstacle", "piece_test"]
    assert 0 < failure["time"] < 1

    limited = IntervalClearance(model)
    for idx, pos in enumerate((-80, 80)):
        data.mocap_pos[0] = [pos / 1000, 0, 0]
        mujoco.mj_forward(model, data)
        failure = limited(data, {"qpos": [], "piece_mm": [pos, 0, 0], "piece_xyzw": [0, 0, 0, 1],
                                 "mode": "tray", "step": "move", "t": idx})
    assert failure["status"] == "inconclusive"


def test_workspace_and_joint_limits_are_checked_in_actual_kinematic_samples():
    model = mujoco.MjModel.from_xml_string("""
        <mujoco><worldbody><body>
          <joint type="slide" axis="1 0 0" range="0 1.1"/>
          <geom type="box" size=".01 .01 .01"/>
          <site name="robot/gripper/pinch"/>
        </body></worldbody></mujoco>
    """)
    checker = MotionChecks(model, robot_policy())
    data = mujoco.MjData(model)
    step = {"step": "transfer", "t": 1.0}
    for position, reason in ((.8, None), (1.0, "point outside cell workspace"), (1.2, "joint limit exceeded")):
        data.qpos[0] = position
        mujoco.mj_forward(model, data)
        failure = checker.check(data, step)
        assert (failure and failure["reason"]) == reason


def test_revised_transfer_passes_every_scenario():
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    p, _, _ = candidate("set", "v2", reference_rules(),
                        {"part.length": 120, "part.height": 16, "part.width": 40})
    p = p.model_copy(update={"cell_version": "cell-v1", "scenario_input": "part-pose-in-tray",
                             "gripper_control": None})
    model = model_for(p.part_size_mm, cell_version=p.cell_version)
    _, original = run_scenario(p, model, next(s for s in scenarios(p.cell_version) if s.scenario_id == "A-left"))
    assert original["status"] == "failed"
    adjusted = p.model_copy(update={"transfer_height_mm": 250})
    results = [run_scenario(adjusted, model, scenario)[1] for scenario in scenarios(p.cell_version)]
    assert len({r["scenario_id"] for r in results}) == 8
    assert all(r["status"] == "passed" for r in results), results
    assert max(r["maximum_sample_motion_mm"] for r in results) <= 1
    assert min(r["minimum_mm"] for r in results) >= 5


def test_short_variant_clears_the_receiving_tray_but_cannot_span_the_legacy_posts():
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    p, _, _ = candidate("set", "v2", reference_rules(),
                        {"part.length": 78, "part.height": 20, "part.width": 40})
    p = p.model_copy(update={"transfer_height_mm": 250,
                             "grasp_supports": propose_grasps(box_mesh(p.part_size_mm), grasp_x_mm=39)})
    legacy = p.model_copy(update={"cell_version": "cell-v1", "scenario_input": "part-pose-in-tray",
                                  "gripper_control": "bilateral-contact"})
    _, old = run_scenario(legacy, model_for(p.part_size_mm, cell_version=legacy.cell_version), scenarios(legacy.cell_version)[0])
    assert old["diagnostic"]["reason"] == "support contact missing"
    assert old["diagnostic"]["geometries"] == ["fixture_right", "piece"]
    model = model_for(p.part_size_mm, cell_version=p.cell_version)
    initial_targets = []
    for scenario in (scenarios()[0], scenarios()[-1]):
        fitted = fit_support(scenario, p.part_size_mm)
        initial_targets.append(transform_points(p, fitted, model)["grasp"])
        trace, result = run_scenario(p, model, scenario)
        assert result["status"] == "passed", result
        assert result["centering"]["residual_angle_deg"] < 1
        assert trace.steps[-1]["step"] == "return"
    first, second = initial_targets
    assert first[0] == pytest.approx(second[0])
    assert first[1].as_quat() == pytest.approx(second[1].as_quat())
