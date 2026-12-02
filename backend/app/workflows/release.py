"""Reproduce the exact neutral file and gate download on human approval."""

import asyncio
import hashlib
import json
from threading import Event
from typing import Literal
from uuid import uuid4

from pydantic import Field

from backend.app.domain.geometry import Contract, Identifier
from backend.app.domain.program import ProgramV1
from backend.app.storage.jobs import Conflict, encode
from backend.app.tools.cell import CURRENT_CELL_VERSION, FIXTURE_DIR, cell_layout, cell_scene_path, profile, scenario_path, scenarios
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.scenario import run_scenario, trace_digest
from backend.app.workflows.publish import Publication
from backend.app.workflows.validate_batch import load_program


class ReleaseDecision(Contract):
    review_id: Identifier
    candidate_revision: Identifier
    batch_id: Identifier
    program_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    decision: Literal["accept", "reject", "comment"]
    comment: str | None = Field(default=None, max_length=4000)


def all_scenarios_passed(expected_ids, results):
    ids = [row["scenario_id"] for row in results]
    return (len(expected_ids) == 8 and len(ids) == 8 and set(ids) == set(expected_ids)
            and all(row["status"] == "passed" for row in results))


def cell_digest(cell_version=CURRENT_CELL_VERSION):
    digest = hashlib.sha256()
    paths = (cell_scene_path(cell_version), cell_layout(cell_version) / "frames.json", scenario_path(cell_version),
             *(FIXTURE_DIR / name for name in ("profile.json", "program.json", "robot-policy.json", "menagerie-revision")))
    for path in paths:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def latest_event(conn, session_id, name):
    row = conn.execute(
        """SELECT json_extract(payload_json,'$.value') FROM events
           WHERE session_id=? AND json_extract(payload_json,'$.name')=?
           ORDER BY seq DESC LIMIT 1""", (session_id, name),
    ).fetchone()
    return json.loads(row[0]) if row else None


def read_artifact(jobs, store, session, artifact_id, kind):
    item = jobs.artifact(session, artifact_id)
    if item["kind"] != kind:
        raise Conflict(f"Expected {kind} artifact")
    data = store.path(item["path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != item["digest"]:
        raise Conflict("Artifact content does not match the recorded digest")
    return json.loads(data)


def check_batch(conn, jobs, session_id, batch_id, report, program):
    session = jobs.session_row(conn, session_id)
    expected_ids = [s.scenario_id for s in scenarios(program.cell_version)]
    if session["active_revision"] != program.geometry_revision:
        raise Conflict("Geometry revision is no longer active")
    if (
        report["program_revision"] != program.revision
        or report["geometry_revision"] != program.geometry_revision
        or report["cell_version"] != program.cell_version
        or report["profile_id"] != program.profile_id
        or program.profile_id != profile().profile_id
        or report["cell_digest"] != cell_digest(program.cell_version)
        or len(report["scenario_ids"]) != 8
        or set(report["scenario_ids"]) != set(expected_ids)
        or not all_scenarios_passed(expected_ids, report["results"])
        or any((row.get("program_revision"), row.get("cell_version"), row.get("profile_id"))
               != (program.revision, program.cell_version, program.profile_id)
               for row in report["results"])
    ):
        raise Conflict("Release requires eight passing results from the same candidate and profile")
    recent = latest_event(conn, session_id, "simulation.completed")
    current = latest_event(conn, session_id, "candidate.ready")
    if (not recent or recent["artifact_id"] != batch_id or not current
            or current["revision_id"] != program.revision or current["artifact_id"] != report["program_id"]):
        raise Conflict("Candidate or simulation batch has been superseded")
    rows = conn.execute(
        """SELECT kind,revision FROM reviews WHERE session_id=? AND decision='accept'
            AND kind IN ('original_drawing','variant_drawing')""", (session_id,),
    ).fetchall()
    if not any(r["kind"] == "original_drawing" for r in rows) or not any(
        r["kind"] == "variant_drawing" and r["revision"] == program.geometry_revision for r in rows
    ):
        raise Conflict("Original and current variant approvals are required")
    current_rules = conn.execute(
        """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
           WHERE session_id=? AND json_extract(payload_json,'$.name') IN
                ('rules.reviewed','rules.corrected') ORDER BY seq DESC LIMIT 1""",
        (session_id,),
    ).fetchone()
    if not current_rules or current_rules[0] != program.rule_set_id:
        raise Conflict("The approved rule set is no longer current")


def check_evidence(conn, session_id, program):
    for point in program.points:
        task = conn.execute("SELECT delivered FROM evidence_outbox WHERE projection_key=?",
                            (f"calculation:{session_id}:{program.revision}:{point.point_id}",)).fetchone()
        if not task or not task["delivered"]:
            raise Conflict("Program evidence is still being projected")


async def prepare_release(jobs, store, job):
    batch_id = job.payload["artifact_id"]
    report = read_artifact(jobs, store, job.session_id, batch_id, "simulation_batch")
    program = load_program(jobs, store, job.session_id, report["program_id"])
    with jobs.db.connect() as conn:
        check_batch(conn, jobs, job.session_id, batch_id, report, program)
    payload = (json.dumps(program.model_dump(mode="json"), allow_nan=False, sort_keys=True,
                          separators=(",", ":"), ensure_ascii=False) + "\n").encode()
    digest = hashlib.sha256(payload).hexdigest()
    imported = ProgramV1.model_validate_json(payload)
    model = model_for(imported.part_size_mm, cell_version=imported.cell_version)
    expected = {item["scenario_id"]: item for item in report["results"]}
    verified = []
    cancelled = Event()
    try:
        jobs.stage(job, "replay_export")
        for index, scenario in enumerate(scenarios(imported.cell_version)):
            trajectory, result = await asyncio.to_thread(
                run_scenario, imported, model, scenario, abort=cancelled.is_set,
            )
            trace = trace_digest(trajectory)
            original = expected[scenario.scenario_id]
            if (result["status"] != "passed" or trace != original["trace_digest"]
                    or result.get("grasp") != original.get("grasp")):
                raise Conflict(f"Exported program did not reproduce {scenario.scenario_id}")
            verified.append({"scenario_id": scenario.scenario_id, "trace_digest": trace})
            jobs.progress(job, {"type": "CUSTOM", "name": "release.replaying", "value": {
                "revision_id": program.revision, "finished": index + 1, "scenario_id": scenario.scenario_id,
            }})
    except asyncio.CancelledError:
        cancelled.set()
        raise

    jobs.stage(job, "verify_evidence")
    for _ in range(30):
        with jobs.db.connect() as conn:
            check_batch(conn, jobs, job.session_id, batch_id, report, program)
            try:
                check_evidence(conn, job.session_id, program)
            except Conflict:
                pass
            else:
                break
        await asyncio.sleep(.5)
    else:
        raise Conflict("Program evidence is still being projected. Retry the release check.")

    directory = store.attempt_dir(job.id, job.attempt)
    path, proof = directory / "program-release.json", directory / "replay.json"
    path.write_bytes(payload)
    proof.write_text(encode({"program_digest": digest, "verified": verified}))
    downloadable = store.seal(path, program.revision, "release_program")
    verification = store.seal(proof, program.revision, "replay_proof")
    release_id = uuid4().hex
    return Publication((downloadable, verification), events=(
        {"type": "CUSTOM", "name": "release.ready", "value": {
            "review_id": release_id, "candidate_revision": program.revision,
            "geometry_revision": program.geometry_revision, "batch_id": report["batch_id"],
            "batch_artifact_id": batch_id, "program_digest": digest,
            "program_artifact_id": downloadable.id, "replay_artifact_id": verification.id,
            "candidate_artifact_id": report["program_id"],
        }},
    ))


def decide(jobs, store, session_id, action: ReleaseDecision):
    with jobs.db.transaction() as conn:
        row = conn.execute("SELECT * FROM releases WHERE id=? AND session_id=?",
                           (action.review_id, session_id)).fetchone()
        if row is None:
            raise KeyError(action.review_id)
        if row["candidate_revision"] != action.candidate_revision or row["digest"] != action.program_digest:
            raise Conflict("Program review is out of date")
        report = read_artifact(jobs, store, session_id, row["batch_artifact_id"], "simulation_batch")
        if action.batch_id != report["batch_id"]:
            raise Conflict("Simulation batch does not match the review")
        if row["decision"] == action.decision and row["comment"] == action.comment:
            return row["id"]
        if row["decision"] in ("accept", "reject"):
            raise Conflict("This program review already has a final decision")
        program = load_program(jobs, store, session_id, report["program_id"])
        check_batch(conn, jobs, session_id, row["batch_artifact_id"], report, program)
        check_evidence(conn, session_id, program)
        proof = read_artifact(jobs, store, session_id, row["replay_artifact_id"], "replay_proof")
        replay = {v["scenario_id"]: v["trace_digest"] for v in proof["verified"]}
        expected = {v["scenario_id"]: v["trace_digest"] for v in report["results"]}
        if proof["program_digest"] != row["digest"] or len(proof["verified"]) != 8 or replay != expected:
            raise Conflict("Program replay evidence does not match the release")
        conn.execute("UPDATE releases SET decision=?,comment=? WHERE id=?",
                     (action.decision, action.comment, row["id"]))
        jobs.event(conn, session_id, {"type": "CUSTOM", "name": "release.decided", "value": {
            "release_id": row["id"], "candidate_revision": row["candidate_revision"],
            "decision": action.decision, "comment": action.comment,
        }})
        return row["id"]
