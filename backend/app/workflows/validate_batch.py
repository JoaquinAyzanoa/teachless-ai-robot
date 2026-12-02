import asyncio
import json
from threading import Event
from typing import Literal
from uuid import uuid4

from pydantic import Field

from backend.app.agents.reglas.recovery import recommend_grip_review, saved_batch_proposal, suggest_grip_correction
from backend.app.domain.geometry import Contract, Identifier
from backend.app.domain.program import ProgramV1
from backend.app.tools.cell import CURRENT_CELL_VERSION, scenarios
from backend.app.tools.geometry import approved_variant_mesh
from backend.app.tools.robotics.capability import capability_evidence
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.scenario import run_scenario, trace_digest
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.publish import Publication


class SimulationCorrection(Contract):
    artifact_id: Identifier
    decision: Literal["accept", "reject", "comment", "revalidate"]
    comment: str = Field(default="", max_length=4000)


def load_program(jobs, store, session, artifact_id):
    artifact = jobs.artifact(session, artifact_id)
    if artifact["kind"] != "program_candidate":
        raise ValueError("Expected a candidate program")
    return ProgramV1.model_validate_json(store.path(artifact["path"]).read_bytes())



async def validate_batch(jobs, store, job):
    from backend.app.workflows.release import cell_digest

    program_id = job.payload["artifact_id"]
    program = load_program(jobs, store, job.session_id, program_id)
    if program.geometry_revision != job.source_revision:
        raise ValueError("Candidate geometry revision is stale")
    batch_id = uuid4().hex
    directory = store.attempt_dir(job.id, job.attempt)
    cancelled = Event()
    model = model_for(program.part_size_mm, cell_version=program.cell_version)
    mesh = approved_variant_mesh(jobs, store, job.session_id, program.geometry_revision)
    cases = scenarios(program.cell_version)
    scenario_ids = [case.scenario_id for case in cases]
    files, rows = [], []
    try:
        jobs.stage(job, "run_validation")
        for index, scenario in enumerate(cases):
            trajectory, row = await asyncio.to_thread(
                run_scenario, program, model, scenario, abort=cancelled.is_set,
            )
            playback = await asyncio.to_thread(serialize_playback, model, trajectory, mesh)
            path = directory / f"{scenario.scenario_id}.json"
            path.write_text(json.dumps(playback, allow_nan=False, separators=(",", ":")))
            item = store.seal(path, program.revision, "trajectory")
            files.append(item)
            rows.append({**row, "trajectory": item.id, "trace_digest": trace_digest(trajectory),
                         "program_revision": program.revision, "profile_id": program.profile_id,
                         "cell_version": program.cell_version})
            jobs.progress(job, {"type": "CUSTOM", "name": "simulation.progress", "value": {
                "batch_id": batch_id, "program_revision": program.revision,
                "scenario_ids": scenario_ids,
                "finished": index + 1, "passed": sum(r["status"] == "passed" for r in rows),
                "scenario_id": scenario.scenario_id, "status": row["status"],
                "reason": (row["diagnostic"] or {}).get("reason"),
            }})
    except asyncio.CancelledError:
        cancelled.set()
        raise
    transfer_failed = any(
        row["status"] != "passed" and (row["diagnostic"] or {}).get("step") == "transfer"
        for row in rows
    )
    correction = None
    if transfer_failed and (program.transfer_height_mm is None or program.transfer_height_mm < 350):
        height = 250 if program.transfer_height_mm is None else min(350, program.transfer_height_mm + 50)
        correction = {"transfer_height_mm": height,
                      "reason": "Raise the carried part before turning and retract along the tool axis."}
    report = {
        "batch_id": batch_id, "program_revision": program.revision, "program_id": program_id,
        "cell_version": program.cell_version, "cell_digest": cell_digest(program.cell_version),
        "transfer_height_mm": program.transfer_height_mm,
        "grip_profile": program.grip_profile,
        "geometry_revision": program.geometry_revision,
        "profile_id": program.profile_id, "scenario_ids": scenario_ids,
        "results": rows, "proposal": correction,
    }
    grip_correction = None
    if program.scenario_input == "fixed-pickup" and any(r["status"] == "failed" for r in rows):
        grip_correction = suggest_grip_correction(report)
        report["proposal"] = grip_correction or correction
        jobs.progress(job, {"type": "CUSTOM", "name": "rules.recovery_checked", "value": {
            "matched": grip_correction is not None,
            "source_kind": grip_correction["procedure"]["source"]["kind"] if grip_correction else None,
        }})
    if recommendation := recommend_grip_review(report):
        report["agent_recommendation"] = recommendation
    path = directory / "simulation-batch.json"
    path.write_text(json.dumps(report, allow_nan=False))
    artifact = store.seal(path, program.revision, "simulation_batch")
    evidence = ()
    if grip_correction:
        evidence = ((f"grip-proposal:{job.session_id}:{batch_id}", {
            "kind": "grip_proposal", "session_id": job.session_id, "batch_id": batch_id,
            "artifact_id": artifact.id, "proposal": grip_correction,
        }),)
    return Publication((*files, artifact), evidence=evidence, events=(
        {"type": "CUSTOM", "name": "simulation.completed", "value": {**report, "artifact_id": artifact.id}},
    ))


def apply_correction(jobs, store, job):
    action = SimulationCorrection.model_validate(job.payload)
    artifact = jobs.artifact(job.session_id, action.artifact_id)
    if artifact["kind"] != "simulation_batch":
        raise ValueError("Expected a simulation batch")
    old = json.loads(store.path(artifact["path"]).read_bytes())
    program = load_program(jobs, store, job.session_id, old["program_id"])
    proposal = saved_batch_proposal(old) if program.scenario_input == "fixed-pickup" else old.get("proposal")
    revalidate = action.decision == "revalidate"
    if program.geometry_revision != job.source_revision or (not revalidate and not proposal):
        raise ValueError("There is no correction for this geometry and batch")
    if revalidate and program.cell_version == CURRENT_CELL_VERSION:
        raise ValueError("This candidate already uses the current cell")
    with jobs.db.connect() as conn:
        latest = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.completed'
               ORDER BY seq DESC LIMIT 1""", (job.session_id,),
        ).fetchone()
        current = conn.execute(
            """SELECT json_extract(payload_json,'$.value.revision_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='candidate.ready'
               ORDER BY seq DESC LIMIT 1""", (job.session_id,),
        ).fetchone()
        if latest is None or latest[0] != artifact["id"] or current is None or current[0] != program.revision:
            raise ValueError("The simulation batch has been superseded")
        calculations = conn.execute(
            "SELECT payload_json FROM evidence_outbox WHERE projection_key LIKE ?",
            (f"calculation:{job.session_id}:{program.revision}:%",),
        ).fetchall()

    decision = {"type": "CUSTOM", "name": "simulation.correction", "value": {
        "batch_id": old["batch_id"], "decision": action.decision, "comment": action.comment,
        "transfer_height_mm": proposal.get("transfer_height_mm") if proposal and not revalidate else None,
        "grip_profile": proposal.get("grip_profile") if proposal and not revalidate else None,
    }}
    if action.decision == "comment" and not action.comment.strip():
        raise ValueError("Enter a correction comment")
    if action.decision in {"comment", "reject"}:
        return Publication(events=(decision,))
    if revalidate:
        changes = {"cell_version": CURRENT_CELL_VERSION, "scenario_input": "fixed-pickup",
                   "gripper_control": "self-centering-contact"}
    elif proposal.get("grip_profile"):
        if proposal != suggest_grip_correction(old):
            raise ValueError("The grip procedure has changed. Revalidate before applying it.")
        changes = {"grip_profile": proposal["grip_profile"], "grip_settings": proposal["procedure"]["settings"]}
    else:
        changes = {"transfer_height_mm": proposal["transfer_height_mm"]}
    revised = ProgramV1.model_validate({**program.model_dump(), **changes, "revision": f"candidate-{uuid4().hex}"})
    pending = []
    checks = {}
    if revalidate:
        mesh = approved_variant_mesh(jobs, store, job.session_id, revised.geometry_revision)
        if mesh is None:
            raise ValueError("Approved CAD mesh is unavailable")
        supports, checks, pending = capability_evidence(revised, mesh)
        revised = revised.model_copy(update={"grasp_supports": supports})
    file = None
    if not pending:
        path = store.attempt_dir(job.id, job.attempt) / "corrected-program.json"
        path.write_text(revised.model_dump_json())
        file = store.seal(path, revised.revision, "program_candidate")
    evidence = []
    affected = ({"grasp", "tray_approach", "seat", "seat_approach"} if changes.get("grip_profile")
                else {"seat_approach", "seat", "safe"})
    for row in calculations:
        calculation = json.loads(row["payload_json"])
        calculation["candidate_revision"] = revised.revision
        calculation["program_id"] = file.id if file else None
        point = calculation["point"]["point_id"]
        if revalidate:
            calculation["cell_version"] = revised.cell_version
            calculation["capability_checks"] = checks.get(point, [])
        if revalidate or point in affected:
            calculation["correction"] = {
                **decision["value"], **({"reason": "Recheck the fixed pickup and contact centering"} if revalidate else proposal),
                "artifact_id": artifact["id"],
            }
        evidence.append((f"calculation:{job.session_id}:{revised.revision}:{point}", calculation))
    if file is None:
        blocked = {item["point_id"] for item in pending}
        return Publication(evidence=tuple(evidence), events=(
            decision, {"type": "CUSTOM", "name": "candidate.pending", "value": {
                "rule_set_id": revised.rule_set_id, "revision_id": revised.geometry_revision, "points": pending,
                "evidence_revision_id": revised.revision,
                "resolved_points": [p.model_dump(mode="json") for p in revised.points if p.point_id not in blocked],
            }},
        ))
    return Publication((file,), evidence=tuple(evidence), events=(
        decision, {"type": "CUSTOM", "name": "candidate.ready", "value": {
            "artifact_id": file.id, "revision_id": revised.revision,
            "geometry_revision": revised.geometry_revision,
            "points": [p.model_dump(mode="json") for p in revised.points],
        }},
    ))
