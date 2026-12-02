import asyncio
import hashlib
import json
from typing import Literal

from backend.app.domain.geometry import Contract, Identifier
from backend.app.infra.settings import ROOT
from backend.app.tools.cell import scenarios
from backend.app.tools.robotics.interpreter import interpret
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.publish import Publication


class BindingChoice(Contract):
    artifact_id: Identifier
    support: Literal["base0", "left", "right"]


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


def simulate_reference(size, revision, scenario, mesh=None):
    part = dict(zip(("part.length", "part.width", "part.height"), size, strict=True))
    program, _, _ = candidate("original-program-r1", revision, reference_rules(), part)
    model = model_for(size)
    result = interpret(program, model, scenario)
    return serialize_playback(model, result, mesh)


async def original_playback(jobs, store, job):
    mesh = jobs.artifact(job.session_id, job.payload["artifact_id"])
    if mesh["kind"] != "mesh":
        raise ValueError("Original playback requires a measured mesh")
    source_id = job.payload.get("source_id")
    if not source_id:
        with jobs.db.connect() as conn:
            event = conn.execute(
                """SELECT json_extract(payload_json,'$.value.source_id') FROM events
                WHERE session_id=? AND json_extract(payload_json,'$.value.artifact_id')=?
                AND json_extract(payload_json,'$.name')='simulation.binding'""",
                (job.session_id, mesh["id"]),
            ).fetchone()
        if event is None:
            raise ValueError("Confirm the proposed support for the original piece")
        source_id = event[0]
    source = jobs.artifact(job.session_id, source_id)
    prepared = ROOT / "fixtures/parts/housing/housing.step"
    with prepared.open("rb") as stream:
        known = source["kind"] == "step" and hashlib.file_digest(stream, "sha256").hexdigest() == source["digest"]
    support = job.payload.get("support")
    if not known and not support:
        return Publication(events=(
            {"type": "CUSTOM", "name": "simulation.binding", "value": {
                "artifact_id": mesh["id"], "source_id": source["id"], "revision_id": mesh["revision"],
                "options": ["base0", "left", "right"],
            }},
        ))
    geometry = json.loads(store.path(mesh["path"]).read_bytes())
    low, high = geometry["bounds_mm"]
    size = [b - a for a, b in zip(low, high)]
    scenario = next(s for s in scenarios() if s.scenario_id == f"A-{support or 'base0'}")
    from backend.app.tools.robotics.frames import fit_support

    scenario = fit_support(scenario, size)
    trajectory = await asyncio.to_thread(simulate_reference, size, mesh["revision"], scenario, geometry)
    output = store.attempt_dir(job.id, job.attempt) / "original-trajectory.json"
    output.write_text(json.dumps(trajectory, allow_nan=False, separators=(",", ":")))
    file = store.seal(output, mesh["revision"], "trajectory")
    return Publication((file,), events=(
        {"type": "CUSTOM", "name": "trajectory.ready", "value": {
            "artifact_id": file.id, "source_id": source["id"], "revision_id": mesh["revision"],
            "status": trajectory["status"], "diagnostic": trajectory["diagnostic"],
        }},
    ))
