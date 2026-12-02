"""Plan and replay automatic grasps on the original geometry."""

import asyncio
import json
from dataclasses import replace
from random import Random
from threading import Event

import numpy as np
from scipy.spatial.transform import Rotation

from backend.app.domain.geometry import Contract, Identifier
from backend.app.tools.cell import scenarios
from backend.app.tools.robotics.frames import fit_support
from backend.app.tools.robotics.grasp_binding import propose_grasps
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.scenario import run_scenario
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.publish import Publication


class ReferenceRefresh(Contract):
    artifact_id: Identifier


def refresh_inputs(jobs, session_id, attachment_id):
    """Authorize a replay of the current attachment after a request or approval."""
    with jobs.db.connect() as conn:
        current = jobs.latest_upload(conn, session_id)
        if current != attachment_id:
            raise ValueError("This simulation belongs to a previous attachment")
        original = conn.execute(
            """SELECT json_extract(d.payload_json,'$.value.mesh_id')
               FROM events d JOIN reviews r ON d.session_id=r.session_id
                 AND json_extract(d.payload_json,'$.value.revision_id')=r.revision
               WHERE d.session_id=? AND json_extract(d.payload_json,'$.name')='drawing.ready'
                 AND r.kind='original_drawing' AND r.decision='accept'
                 AND (json_extract(d.payload_json,'$.value.source_id')=? OR
                   json_extract(d.payload_json,'$.value.source_id') IN (
                     SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
                     WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
                       AND json_extract(payload_json,'$.value.source_id')=?
                   ))
               ORDER BY d.seq DESC LIMIT 1""",
            (session_id, attachment_id, session_id, attachment_id),
        ).fetchone()
        requested = conn.execute(
            """SELECT 1 FROM jobs WHERE session_id=? AND operation='chat'
               AND json_extract(payload_json,'$.artifact_id')=? LIMIT 1""",
            (session_id, attachment_id),
        ).fetchone()
    source = jobs.artifact(session_id, attachment_id)
    if source["kind"] == "step" and (requested or original):
        return "prepare_step_simulation", {"artifact_id": attachment_id}
    if original:
        return "simulate_reference", {"artifact_id": original[0], "source_id": attachment_id}
    raise ValueError("Send a message or approve the reconstructed drawing to start simulation")


def reference_rules():
    return [
        {"rule": {"rule_id": "original-center", "rule_revision": "r1", "target": "grasp.x",
                  "frame": "part", "unit": "mm", "explanation": "Original center",
                  "expr": {"op": "scale", "factor": .5, "arg": {"op": "field", "id": "part.length"}}},
         "decision": {"status": "accept"}},
        {"rule": {"rule_id": "original-approach", "rule_revision": "r1", "target": "tray_approach.z",
                  "frame": "tray", "unit": "mm", "explanation": "Original approach height",
                  "expr": {"op": "add", "left": {"op": "field", "id": "part.height"},
                           "right": {"op": "constant", "value_mm": 35}}},
         "decision": {"status": "accept"}},
    ]



def preview_scenario(source_id, size):
    base = scenarios()[0]
    random = Random(source_id)
    yaw_deg = random.choice((-1, 1)) * random.uniform(6, 12)
    rotation = Rotation.from_euler("z", yaw_deg, degrees=True) * base.pose.rotation
    center = np.asarray(size) / 2
    origin = np.asarray(base.pose.apply(center)) - rotation.apply(center)
    pose = base.pose.model_copy(update={"xyz_mm": tuple(origin), "xyzw": tuple(rotation.as_quat())})
    scenario = base.model_copy(update={"scenario_id": f"{base.tray_position}-preview", "orientation": "preview", "pose": pose})
    return fit_support(scenario, size), yaw_deg


async def prepare_step_simulation(jobs, store, job):
    source_id = job.payload["artifact_id"]
    with jobs.db.connect() as conn:
        if jobs.latest_upload(conn, job.session_id) != source_id:
            return Publication()
        preview = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='mesh.ready'
               AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (job.session_id, source_id),
        ).fetchone()
    if not preview:
        raise ValueError("The STEP preview could not be opened")
    return await original_playback(jobs, store, replace(job, payload={
        "artifact_id": preview[0], "source_id": source_id,
    }))


async def original_playback(jobs, store, job):
    # Older sessions may have work queued for a discarded manual grasp selection.
    source_id = job.payload.get("source_id")
    if not source_id:
        return Publication()
    mesh = jobs.artifact(job.session_id, job.payload["artifact_id"])
    if mesh["kind"] != "mesh":
        raise ValueError("Original playback requires a measured mesh")
    with jobs.db.connect() as conn:
        if jobs.latest_upload(conn, job.session_id) != source_id:
            return Publication()
        if conn.execute(
            """SELECT 1 FROM events WHERE session_id=?
               AND json_extract(payload_json,'$.name')='reference.simulated'
               AND json_extract(payload_json,'$.value.source_id')=?
               AND json_extract(payload_json,'$.value.revision_id')=?
               AND json_array_length(payload_json,'$.value.results')=1 LIMIT 1""",
            (job.session_id, source_id, mesh["revision"]),
        ).fetchone():
            return Publication()
    geometry = json.loads(store.path(mesh["path"]).read_bytes())
    low, high = geometry["bounds_mm"]
    size = [b - a for a, b in zip(low, high, strict=True)]
    part = dict(zip(("part.length", "part.width", "part.height"), size, strict=True))
    program, _, _ = candidate("original-program-r1", mesh["revision"], reference_rules(), part)
    jobs.stage(job, "plan_grasps")
    supports = await asyncio.to_thread(propose_grasps, geometry, grasp_x_mm=size[0] / 2)
    program = program.model_copy(update={"grasp_supports": supports, "transfer_height_mm": 250,
                                         "gripper_control": "bilateral-contact"})
    model = model_for(size)
    directory = store.attempt_dir(job.id, job.attempt)
    cancelled = Event()
    scenario, yaw_deg = preview_scenario(source_id, size)
    try:
        jobs.stage(job, "run_original")
        trace, row = await asyncio.to_thread(run_scenario, program, model, scenario, abort=cancelled.is_set)
        playback = await asyncio.to_thread(serialize_playback, model, trace, geometry)
    except asyncio.CancelledError:
        cancelled.set()
        raise
    path = directory / "original-preview.json"
    path.write_text(json.dumps(playback, allow_nan=False, separators=(",", ":")))
    item = store.seal(path, mesh["revision"], "trajectory")
    row.update(trajectory=item.id, initial_pose=scenario.pose.model_dump(mode="json"), yaw_deg=yaw_deg)
    return Publication((item,), events=(
        {"type": "CUSTOM", "name": "reference.simulated", "value": {
            "source_id": source_id, "revision_id": mesh["revision"], "results": [row],
        }},
    ))
