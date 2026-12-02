import asyncio
import json

import mujoco
import pytest
from fastapi.testclient import TestClient

from backend.app.agents.reglas import recovery
from backend.app.api.catalog import service_jobs
from backend.app.api.events import public_event
from backend.app.api.main import app
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.project_evidence import evidence_payload
from backend.app.tools.cell import robot_policy, scenarios
from backend.app.tools.robotics.clearance import Clearance, signed_distance_mm
from backend.app.tools.robotics.frames import fit_support, transform_points
from backend.app.tools.robotics.grasp_binding import propose_grasps
from backend.app.tools.robotics.motion_checks import MotionChecks
from backend.app.tools.robotics.scenario import IntervalClearance, run_scenario
from backend.app.tools.robotics.scene import model_for
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.publish import publish
from backend.app.workflows.reference_playback import reference_rules
from backend.app.workflows.validate_batch import apply_correction, load_program, validate_batch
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


def test_rules_agent_requires_a_cell_procedure_and_a_matching_failure(monkeypatch):
    row = {"scenario_id": "A-base-p4", "status": "failed", "diagnostic": {
        "step": "close", "reason": "part did not center",
    }}
    report = {"cell_version": "cell-v3", "results": [row]}
    assert recovery.suggest_grip_correction({**report, "results": [{**row, "status": "passed"}]}) is None
    assert recovery.suggest_grip_correction({**report, "grip_profile": "gradual"}) is None
    assert recovery.suggest_grip_correction({**report, "cell_version": "cell-v2"}) is None
    row["diagnostic"] = {"step": "close", "reason": "collision", "geometries": ["arm", "tray"]}
    assert recovery.suggest_grip_correction(report) is None
    row["diagnostic"] = {"step": "close", "reason": "collision", "geometries": ["tray", "piece_body"]}
    proposal = recovery.suggest_grip_correction(report)
    assert recovery.saved_batch_proposal({**report, "proposal": None}) == proposal
    assert proposal["procedure"]["source"]["kind"] == "demo_validation"
    assert proposal["procedure"]["matched_scenarios"] == [row["scenario_id"]]
    nodes, edges = evidence_payload(None, "proposal", {"kind": "grip_proposal", "session_id": "session",
                                     "batch_id": "failed-batch", "artifact_id": "batch", "proposal": proposal})
    by_label = {label: (key, props) for key, label, props in nodes}
    batch_key = by_label["SimulationBatch"][0]
    procedure_key = by_label["RecoveryProcedure"][0]
    source_key, source = by_label["ProcedureSource"]
    assert source["source_kind"] == "demo_validation" and source["reference"].startswith("tests/")
    assert edges == [(batch_key, "SUGGESTS", procedure_key), (procedure_key, "SUPPORTED_BY", source_key)]
    monkeypatch.setattr(recovery, "grip_recovery", lambda _: None)
    assert recovery.suggest_grip_correction(report) is None


def test_exhausted_grip_review_is_advice_and_does_not_create_an_adjustment():
    batch = {"cell_version": "cell-v3", "grip_profile": "gradual", "proposal": None, "results": [
        {"scenario_id": "A-base-m8", "status": "failed", "diagnostic": {"step": "lower", "reason": "collision"}},
        {"scenario_id": "A-base-p8", "status": "failed", "diagnostic": {"step": "close", "reason": "grasp contact missing"}},
    ]}
    assert recovery.suggest_grip_correction(batch) is None
    advisory = {"author": "agent", "actions": ["review_gripper_approach", "review_jaw_contact"]}
    assert recovery.recommend_grip_review(batch) == advisory
    assert recovery.recommend_grip_review({**batch, "proposal": {"grip_profile": "gradual"}}) is None
    assert recovery.recommend_grip_review({**batch, "results": [{"status": "passed"}]}) is None
    event = public_event({"payload": {"type": "CUSTOM", "name": "simulation.completed", "value": batch},
                          "job_id": None, "attempt": None})
    assert event["value"]["agent_recommendation"] == advisory
    assert event["value"]["proposal"] is None
    assert "agent_recommendation" not in batch


def test_saved_failed_closure_offers_an_adjustment_and_rechecks_all_eight(tmp_path, monkeypatch):
    if not (ROOT / "data/menagerie/revision").exists():
        pytest.skip("Run scripts/setup-models")
    monkeypatch.setenv("TEACHLESS_DATA_DIR", str(tmp_path))
    jobs = service_jobs()
    store = ArtifactStore(tmp_path)
    session = jobs.create_session(revision="v1")
    program, _, _ = candidate("set", "v1", reference_rules(),
                              {"part.length": 100, "part.width": 60, "part.height": 16})
    path = tmp_path / "program.json"
    path.write_text(program.model_dump_json(exclude={"grip_profile", "grip_settings"}))
    artifact = store.seal(path, program.revision, "program_candidate")
    with jobs.db.transaction() as conn:
        jobs.insert_artifact(conn, session, artifact)
        jobs.event(conn, session, {"type": "CUSTOM", "name": "candidate.ready", "value": {
            "artifact_id": artifact.id, "revision_id": program.revision, "geometry_revision": "v1", "points": [],
        }})
    jobs.submit(session, "baseline", "validate_batch", {"artifact_id": artifact.id}, "v1")
    baseline = jobs.claim()
    original = asyncio.run(validate_batch(jobs, store, baseline))
    report = original.events[0]["value"]
    assert len(report["results"]) == 8
    assert all(row["status"] == "failed" and row["diagnostic"]["step"] == "close" for row in report["results"])
    assert publish(jobs, baseline, original) == "completed"
    assert jobs.claim() is None
    with jobs.db.connect() as conn:
        evidence, = conn.execute("SELECT payload_json FROM evidence_outbox WHERE projection_key LIKE 'grip-proposal:%'").fetchone()
    assert json.loads(evidence)["proposal"] == report["proposal"]
    client = TestClient(app)
    url = f"/api/v1/sessions/{session}"
    events = [entry["event"] for entry in client.get(url).json()["events"]]
    consultation, = [e["value"] for e in events if e.get("name") == "rules.recovery_checked"]
    assert consultation == {"matched": True, "source_kind": "demo_validation"}
    saved, = [e["value"] for e in events if e.get("name") == "simulation.completed"]
    proposal = saved["proposal"]
    assert proposal["grip_profile"] == "gradual"
    assert proposal["procedure"]["source"]["kind"] == "demo_validation"
    assert len(proposal["procedure"]["matched_scenarios"]) == 8
    response = client.post(f"{url}/commands", json={"kind": "correct_simulation", "command_id": "adjust",
                           "revision_id": "v1", "payload": {"artifact_id": saved["artifact_id"], "decision": "accept"}})
    assert response.status_code == 202
    correction = jobs.claim()
    assert publish(jobs, correction, apply_correction(jobs, store, correction)) == "completed"
    validation = jobs.claim()
    assert validation.operation == "validate_batch"
    revised = load_program(jobs, store, session, validation.payload["artifact_id"])
    assert revised.grip_profile == "gradual"
    assert revised.grip_settings.model_dump() == proposal["procedure"]["settings"]
    assert revised.transfer_height_mm == program.transfer_height_mm
    assert revised.actions == program.actions
    publication = asyncio.run(validate_batch(jobs, store, validation))
    rerun = publication.events[0]["value"]
    assert len(rerun["results"]) == 8
    assert all(row["status"] == "passed" for row in rerun["results"]), rerun["results"]
    assert rerun["proposal"] is None
    assert publish(jobs, validation, publication) == "completed"
    assert jobs.claim().operation == "prepare_release"
