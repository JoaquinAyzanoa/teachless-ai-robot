import asyncio
import hashlib
import json
from dataclasses import replace

from pydantic import model_validator

from backend.app.domain.geometry import Contract, Identifier
from backend.app.infra.settings import ROOT
from backend.app.tools.cell import PartBinding, robot_policy, scenarios
from backend.app.tools.robotics.frames import fit_support
from backend.app.tools.robotics.grasp_binding import Support, propose_grasps
from backend.app.tools.robotics.interpreter import interpret
from backend.app.tools.robotics.scene import model_for
from backend.app.tools.robotics.trajectory import serialize_playback
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.publish import Publication


class BindingChoice(Contract):
    artifact_id: Identifier
    mesh_revision: Identifier
    support: Support | None = None
    grasp_faces: tuple[Identifier, Identifier] | None = None

    @model_validator(mode="after")
    def complete_pair(self):
        if (self.support is None) != (self.grasp_faces is None):
            raise ValueError("Confirm the support and both grasp faces")
        if self.grasp_faces is not None and len(set(self.grasp_faces)) != 2:
            raise ValueError("Choose two distinct grasp faces")
        return self


class ReferenceRefresh(Contract):
    artifact_id: Identifier


def refresh_inputs(jobs, store, session_id, trajectory_id):
    """Reuse the current source and the actual confirmed grasp from an older playback."""
    with jobs.db.connect() as conn:
        source_id = jobs.latest_upload(conn, session_id)
        event = conn.execute(
            """SELECT json_extract(payload_json,'$.value') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='trajectory.ready'
               AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (session_id, source_id),
        ).fetchone()
        trajectory = json.loads(event[0]) if event else {}
        if trajectory.get("artifact_id") != trajectory_id:
            raise ValueError("This simulation belongs to a previous attachment or selection")
        preview = conn.execute(
            """SELECT json_extract(payload_json,'$.value.artifact_id') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='mesh.ready'
               AND json_extract(payload_json,'$.value.source_id')=?
               AND json_extract(payload_json,'$.value.revision_id')=? ORDER BY seq DESC LIMIT 1""",
            (session_id, source_id, trajectory["revision_id"]),
        ).fetchone()

    if binding_id := trajectory.get("binding_id"):
        binding = jobs.artifact(session_id, binding_id)
        data = json.loads(store.path(binding["path"]).read_bytes())
        return BindingChoice(
            artifact_id=data["mesh_id"], mesh_revision=data["revision_id"],
            support=data["support"], grasp_faces=data["grasp_faces"],
        ).model_dump(mode="json")
    if preview:
        return {"artifact_id": preview[0], "source_id": source_id}
    raise ValueError("Confirm the grasp faces to update this simulation")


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


def simulate_reference(size, revision, scenario, mesh=None, grasp=None):
    part = dict(zip(("part.length", "part.width", "part.height"), size, strict=True))
    program, _, _ = candidate("original-program-r1", revision, reference_rules(), part)
    model = model_for(size)
    result = interpret(program, model, scenario, grasp=grasp)
    playback = serialize_playback(model, result, mesh)
    if grasp is not None:
        playback["grasp"] = grasp.model_dump(mode="json")
        playback["grasp_transform"] = result.grasp_transform
        playback["apertures_mm"] = result.apertures_mm
    return playback


def current_binding(jobs, session_id, mesh_id):
    with jobs.db.connect() as conn:
        last_source = jobs.latest_upload(conn, session_id)
        last_proposal = conn.execute(
            """SELECT json_extract(payload_json,'$.value') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.binding'
               AND json_extract(payload_json,'$.value.source_id')=?
               ORDER BY seq DESC LIMIT 1""", (session_id, last_source),
        ).fetchone()
    if last_proposal:
        proposal = json.loads(last_proposal[0])
        if proposal["artifact_id"] == mesh_id:
            return proposal
    raise ValueError("This grasp selection belongs to a previous attachment")


def selection_from(proposals, choice):
    proposal = next((item for item in proposals if item.support == choice.support), None)
    grasp = next((pair for pair in proposal.pairs if set(pair.faces) == set(choice.grasp_faces)), None) if proposal else None
    if grasp is None:
        raise ValueError("Select opposing grasp faces compatible with this support and gripper aperture")
    return proposal, grasp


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
        prepared = conn.execute(
            """SELECT 1 FROM events WHERE session_id=?
               AND json_extract(payload_json,'$.name') IN ('trajectory.ready', 'simulation.binding')
               AND json_extract(payload_json,'$.value.source_id')=? LIMIT 1""",
            (job.session_id, source_id),
        ).fetchone()
    if prepared:
        return Publication()
    if not preview:
        raise ValueError("The STEP preview could not be opened")
    return await original_playback(jobs, store, replace(job, payload={
        "artifact_id": preview[0], "source_id": source_id,
    }))


async def original_playback(jobs, store, job):
    mesh = jobs.artifact(job.session_id, job.payload["artifact_id"])
    if mesh["kind"] != "mesh":
        raise ValueError("Original playback requires a measured mesh")
    source_id = job.payload.get("source_id")
    choice = None
    if not source_id:
        choice = BindingChoice.model_validate(job.payload)
        if mesh["revision"] != choice.mesh_revision:
            raise ValueError("These faces belong to a different geometry revision")
        source_id = current_binding(jobs, job.session_id, mesh["id"])["source_id"]
    source = jobs.artifact(job.session_id, source_id)
    prepared = ROOT / "fixtures/parts/housing/housing.step"
    with prepared.open("rb") as stream:
        known = source["kind"] == "step" and hashlib.file_digest(stream, "sha256").hexdigest() == source["digest"]

    geometry = json.loads(store.path(mesh["path"]).read_bytes())
    low, high = geometry["bounds_mm"]
    size = [b - a for a, b in zip(low, high, strict=True)]
    support = choice.support if choice else None
    grasp = None
    details = ()
    artifacts = ()
    if not known:
        proposals = await asyncio.to_thread(propose_grasps, geometry)
        if support is None:
            return Publication(events=(
                {"type": "CUSTOM", "name": "simulation.binding", "value": {
                    "artifact_id": mesh["id"], "source_id": source["id"], "revision_id": mesh["revision"],
                    "proposals": [value.model_dump(mode="json") for value in proposals],
                }},
            ))
        proposal, grasp = selection_from(proposals, choice)

    scenario = fit_support(next(s for s in scenarios() if s.scenario_id == f"A-{support or 'base0'}"), size)
    trajectory = await asyncio.to_thread(simulate_reference, size, mesh["revision"], scenario, geometry, grasp)
    if grasp is not None:
        current_binding(jobs, job.session_id, mesh["id"])
        binding = PartBinding(
            revision_id=mesh["revision"], support_faces=proposal.support_faces,
            grasp_faces=grasp.faces, part_frame=scenario.pose, confirmed=True,
        )
        value = {"mesh_id": mesh["id"], "source_id": source_id, "support": support,
                 **binding.model_dump(mode="json"), "grasp": grasp.model_dump(mode="json")}
        binding_path = store.attempt_dir(job.id, job.attempt) / "grasp-binding.json"
        binding_path.write_text(json.dumps(value, allow_nan=False))
        binding_file = store.seal(binding_path, mesh["revision"], "part_binding")
        artifacts = (binding_file,)
        details = ({"type": "CUSTOM", "name": "simulation.binding.confirmed",
                    "value": {**value, "artifact_id": binding_file.id}},)
    output = store.attempt_dir(job.id, job.attempt) / "original-trajectory.json"
    output.write_text(json.dumps(trajectory, allow_nan=False, separators=(",", ":")))
    file = store.seal(output, mesh["revision"], "trajectory")
    return Publication((*artifacts, file), events=(*details,
        {"type": "CUSTOM", "name": "trajectory.ready", "value": {
            "artifact_id": file.id, "source_id": source["id"], "revision_id": mesh["revision"],
            "status": trajectory["status"], "diagnostic": trajectory["diagnostic"],
            "binding_id": artifacts[0].id if artifacts else None,
            "motion_policy": robot_policy().policy_id,
        }},
    ))
