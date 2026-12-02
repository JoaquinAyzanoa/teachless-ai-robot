import asyncio
import json
from threading import Event
from typing import Literal
from uuid import uuid4

from pydantic import Field

from backend.app.domain.geometry import Contract, Identifier
from backend.app.domain.program import ProgramV1
from backend.app.tools.cell import scenarios
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.scenario import run_scenario, trace_digest
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.publish import Publication


class SimulationCorrection(Contract):
    artifact_id: Identifier
    decision: Literal["accept", "comment"]
    comment: str = Field(default="", max_length=4000)


def load_program(jobs, store, session, artifact_id):
    artifact = jobs.artifact(session, artifact_id)
    if artifact["kind"] != "program_candidate":
        raise ValueError("Expected a candidate program")
    return ProgramV1.model_validate_json(store.path(artifact["path"]).read_bytes())


def validated_mesh(jobs, store, session_id, program):
    """Select the CAD mesh sealed with the approved variant revision."""
    with jobs.db.connect() as conn:
        review = conn.execute(
            """SELECT artifact_ids_json FROM reviews WHERE session_id=? AND revision=?
               AND kind='variant_drawing' AND decision='accept' ORDER BY rowid DESC LIMIT 1""",
            (session_id, program.geometry_revision),
        ).fetchone()
    if review is None:
        return None
    ids = json.loads(review["artifact_ids_json"])
    for item in ids:
        row = jobs.artifact(session_id, item)
        if row["kind"] == "mesh" and row["revision"] == program.geometry_revision:
            payload = store.path(row["path"]).read_bytes()
            return json.loads(payload)
    return None


async def validate_batch(jobs, store, job):
    from backend.app.workflows.release import cell_digest

    program_id = job.payload["artifact_id"]
    program = load_program(jobs, store, job.session_id, program_id)
    if program.geometry_revision != job.source_revision:
        raise ValueError("Candidate geometry revision is stale")
    batch_id = uuid4().hex
    directory = store.attempt_dir(job.id, job.attempt)
    cancelled = Event()
    model = model_for(program.part_size_mm)
    mesh = validated_mesh(jobs, store, job.session_id, program)
    files, rows = [], []
    try:
        for index, scenario in enumerate(scenarios()):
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
                "finished": index + 1, "passed": sum(r["status"] == "passed" for r in rows),
            }})
    except asyncio.CancelledError:
        cancelled.set()
        raise
    failures = [r for r in rows if r["status"] != "passed"]
    correction = None
    if failures and (program.transfer_height_mm is None or program.transfer_height_mm < 350):
        height = 250 if program.transfer_height_mm is None else program.transfer_height_mm + 50
        correction = {"transfer_height_mm": height,
                      "reason": "Raise the carried part before turning and retract along the tool axis."}
    report = {
        "batch_id": batch_id, "program_revision": program.revision, "program_id": program_id,
        "cell_version": program.cell_version, "cell_digest": cell_digest(),
        "geometry_revision": program.geometry_revision,
        "profile_id": program.profile_id, "scenario_ids": [s.scenario_id for s in scenarios()],
        "results": rows, "proposal": correction,
    }
    path = directory / "simulation-batch.json"
    path.write_text(json.dumps(report, allow_nan=False))
    artifact = store.seal(path, program.revision, "simulation_batch")
    return Publication((*files, artifact), events=(
        {"type": "CUSTOM", "name": "simulation.completed", "value": {**report, "artifact_id": artifact.id}},
    ))


def apply_correction(jobs, store, job):
    action = SimulationCorrection.model_validate(job.payload)
    artifact = jobs.artifact(job.session_id, action.artifact_id)
    if artifact["kind"] != "simulation_batch":
        raise ValueError("Expected a simulation batch")
    old = json.loads(store.path(artifact["path"]).read_bytes())
    program = load_program(jobs, store, job.session_id, old["program_id"])
    if program.geometry_revision != job.source_revision or not old["proposal"]:
        raise ValueError("There is no correction for this geometry and batch")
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
    }}
    if action.decision == "comment":
        if not action.comment.strip():
            raise ValueError("Enter a correction comment")
        return Publication(events=(decision,))
    revised = program.model_copy(update={
        "revision": f"candidate-{uuid4().hex}", "transfer_height_mm": old["proposal"]["transfer_height_mm"],
    })
    path = store.attempt_dir(job.id, job.attempt) / "corrected-program.json"
    path.write_text(revised.model_dump_json())
    file = store.seal(path, revised.revision, "program_candidate")
    evidence = []
    for row in calculations:
        calculation = json.loads(row["payload_json"])
        calculation["candidate_revision"] = revised.revision
        calculation["program_id"] = file.id
        point = calculation["point"]["point_id"]
        if point in {"seat_approach", "seat", "safe"}:
            calculation["correction"] = {
                **decision["value"], **old["proposal"], "artifact_id": artifact["id"],
            }
        evidence.append((f"calculation:{job.session_id}:{revised.revision}:{point}", calculation))
    return Publication((file,), evidence=tuple(evidence), events=(
        decision, {"type": "CUSTOM", "name": "candidate.ready", "value": {
            "artifact_id": file.id, "revision_id": revised.revision,
            "geometry_revision": revised.geometry_revision,
            "points": [p.model_dump(mode="json") for p in revised.points],
        }},
    ))
