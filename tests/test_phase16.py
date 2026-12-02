import numpy as np
import pytest
from scipy.spatial.transform import Rotation

from backend.app.domain.grasp import GraspPair
from backend.app.infra.settings import ROOT
from backend.app.tools.cell import frames, scenarios
from backend.app.tools.robotics.frames import fit_support, placement_pose
from backend.app.tools.robotics.interpreter import interpret
from backend.app.tools.robotics.reach import arm_indices, home_configuration
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.reference_playback import reference_rules


@pytest.fixture
def prepared():
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    program, _, _ = candidate("ref", "r1", reference_rules(),
                              {"part.length": 100, "part.width": 40, "part.height": 16})
    return program.model_copy(update={"cell_version": "cell-v2", "scenario_input": "part-pose-in-tray",
                                      "gripper_control": None})


@pytest.mark.parametrize("scenario_id", ["A-base0", "B-left"])
def test_reference_completes_grasp_place_and_return(prepared, scenario_id):
    model = model_for(prepared.part_size_mm, cell_version=prepared.cell_version)
    scenario = next(s for s in scenarios(prepared.cell_version) if s.scenario_id == scenario_id)
    trajectory = interpret(prepared, model, scenario)
    assert trajectory.status == "passed", trajectory.diagnostic
    assert trajectory.apertures_mm["release"] == pytest.approx(85, abs=.01)
    assert trajectory.apertures_mm["close"] == pytest.approx(40 if scenario_id == "A-base0" else 16, abs=.01)
    assert trajectory.grasp_transform["parent"] == "tcp"
    carry = [step for step in trajectory.steps if step["mode"] == "attached"]
    offsets = []
    for step in carry:
        delta = np.asarray(step["piece_mm"]) - np.asarray(step["tcp_mm"])
        offsets.append(Rotation.from_quat(step["tcp_xyzw"]).inv().apply(delta))
    assert len(offsets) > 2
    assert np.max(abs(np.asarray(offsets) - offsets[0])) < 1e-6
    seated = [step for step in trajectory.steps if step["mode"] == "seated"]
    cell_frames = frames(prepared.cell_version)
    pickup = cell_frames[scenario.pose.parent].compose(scenario.pose)
    target = placement_pose(prepared, pickup, cell_frames)
    assert seated[-1]["piece_mm"] == pytest.approx(target.xyz_mm, abs=.5)
    assert seated[0]["piece_mm"] == seated[-1]["piece_mm"]
    arm = arm_indices(model)
    assert np.asarray(trajectory.steps[-1]["qpos"])[arm] == pytest.approx(home_configuration(model)[arm])


def test_incompatible_aperture_prevents_lifting(prepared):
    program = prepared.model_copy(update={"part_size_mm": (100, 91, 16)})
    model = model_for(program.part_size_mm, cell_version=program.cell_version)
    trajectory = interpret(program, model, scenarios(prepared.cell_version)[0])
    assert trajectory.status == "failed"
    assert "aperture" in trajectory.diagnostic["reason"]
    assert not any(step["mode"] == "attached" for step in trajectory.steps)


def test_unilateral_contact_stops_closure_without_lifting(prepared):
    program = prepared.model_copy(update={"gripper_control": "bilateral-contact"})
    model = model_for(program.part_size_mm, cell_version=program.cell_version)
    model.geom("piece_body").pos[1] += .003
    grasp = GraspPair(faces=("near", "far"), width_mm=40, contact_points_mm=((50, 0, 12), (50, 40, 12)))
    trajectory = interpret(program, model, scenarios(prepared.cell_version)[0], grasp=grasp)
    assert trajectory.status == "failed"
    assert trajectory.diagnostic["step"] == "close"
    assert trajectory.diagnostic["reason"] == "grasp contact missing"
    assert trajectory.pad_gaps_mm is None and trajectory.grasp_transform is None
    assert not any(step["mode"] == "attached" for step in trajectory.steps)


def test_reference_sequence_and_signals_cannot_be_omitted(prepared):
    program = prepared.model_copy(update={"actions": prepared.actions[:-1]})
    model = model_for(program.part_size_mm, cell_version=program.cell_version)
    trajectory = interpret(program, model, scenarios(prepared.cell_version)[0])
    assert trajectory.status == "failed"
    assert "sequence" in trajectory.diagnostic["reason"]
    assert not trajectory.steps


def test_playback_renders_the_approved_mesh_inside_the_collision_envelope(prepared):
    model = model_for(prepared.part_size_mm, cell_version=prepared.cell_version)
    trajectory = interpret(prepared, model, scenarios(prepared.cell_version)[0])
    mesh = {"bounds_mm": [[10, 20, 30], [110, 60, 46]],
            "vertices": [10, 20, 30, 110, 20, 30, 10, 60, 30], "indices": [0, 1, 2]}
    playback = serialize_playback(model, trajectory, mesh)
    part, = [geom for geom in playback["geometry"] if geom["name"] == "piece_body"]
    assert part["type"] == "mesh" and part["indices"] == [0, 1, 2]
    assert part["vertices"][:3] == pytest.approx((-.05, -.02, -.008))


def test_confirmed_own_piece_stays_near_the_work_area_between_home_and_pick(prepared):
    from backend.app.tools.robotics.frames import fit_support
    from backend.app.tools.robotics.grasp_binding import GraspPair

    program = prepared.model_copy(update={"part_size_mm": (78, 40, 16)})
    scenario = fit_support(scenarios(prepared.cell_version)[0], program.part_size_mm)
    selection = GraspPair(
        faces=("face-1", "face-3"), width_mm=40,
        contact_points_mm=((39, 0, 12), (39, 40, 12)),
    )
    model = model_for(program.part_size_mm, cell_version=program.cell_version)
    trajectory = interpret(program, model, scenario, grasp=selection)
    assert trajectory.status == "passed", trajectory.diagnostic
    for phase in ("approach", "return"):
        start = next(index for index, step in enumerate(trajectory.steps) if step["step"] == phase)
        tcp = np.asarray([trajectory.steps[start - 1]["tcp_mm"], *(
            step["tcp_mm"] for step in trajectory.steps if step["step"] == phase
        )])
        assert tcp[:, 2].max() <= tcp[[0, -1], 2].max() + 100, phase
        assert np.linalg.norm(np.diff(tcp, axis=0), axis=1).sum() < 1_500, phase


def test_legacy_right_side_grasp_reports_post_interference_before_release(prepared):
    program = prepared.model_copy(update={"part_size_mm": (78, 40, 16), "cell_version": "cell-v1"})
    scenario = fit_support(next(s for s in scenarios(program.cell_version) if s.scenario_id == "A-right"), program.part_size_mm)
    selection = GraspPair(
        faces=("face-4", "face-2"), width_mm=16,
        contact_points_mm=((39, 10, 0), (39, 10, 16)),
    )
    trajectory = interpret(program, model_for(program.part_size_mm, cell_version=program.cell_version), scenario, grasp=selection)
    assert trajectory.status == "failed"
    assert trajectory.diagnostic["step"] == "release"
    assert "fixture_left" in trajectory.diagnostic["geometries"]
    assert trajectory.diagnostic["distance_mm"] < 0
    assert not any(step["mode"] == "seated" for step in trajectory.steps)
