import json

from backend.app.agents.reglas.recovery import recommend_grip_review, saved_batch_proposal
from backend.app.domain.simulation import GripAdjustment, GripAdvice, GripSettings
from backend.app.tools.cell import gradual_grip_settings, profile, scenarios
from backend.app.workflows.agent_run import job_audit, run_agent
from backend.app.workflows.publish import Publication
from backend.app.workflows.validate_batch import current_validation, validation_basis


PROMPT = (
    "Assess a fixed-pickup robot simulation based on the measured failures and prior attempts. "
    "Change only the depth the jaws descend below the standard pickup and the closing speed. "
    "A smaller grip_depth_mm raises the jaws. stroke_per_second is a fraction of the full jaw stroke per second. "
    "Use one setting for all eight scenarios. Preserve contact hold time, closure timeout, pose range, "
    "robot, tool, limits and all other settings. Address both descent clearance and reliable bilateral contact "
    "when both failed. Stay within the supplied depth bound and do not repeat any listed settings. "
    "If there is a plausible untested adjustment, return adjust_grip, its numbers and a brief explanation "
    "of which failures it targets. It is an experiment for technician approval and simulation. "
    "If there is no plausible adjustment within the available settings and limits, return no_adjustment. "
    "Return review_tool if the measured failures suggest a different gripper or jaw design, and explain "
    "what property of the tool should be reviewed. Never claim that a setting or a new tool passes, "
    "or that a physical impossibility has been proven by unsuccessful trials alone. "
    "Use at most two short sentences, no preamble or recap of the outputs. Refer to pickup angles, not "
    "internal identifiers. Do not infer a timeout or another failure cause unless the diagnostic reports it."
)


def baseline(report, program):
    basis = validation_basis(program)
    if (program.scenario_input != "fixed-pickup" or saved_batch_proposal(report)
            or not recommend_grip_review(report)):
        raise ValueError("This batch does not need an AI grip adjustment")
    expected = basis["scenario_ids"]
    results = [row["scenario_id"] for row in report["results"]]
    if (report["program_revision"] != program.revision or report["geometry_revision"] != program.geometry_revision
            or report["cell_version"] != program.cell_version
            or report["profile_id"] != program.profile_id or profile().profile_id != program.profile_id
            or any(report.get(key) != value for key, value in basis.items())
            or len(expected) != 8 or sorted(results) != sorted(expected)):
        raise ValueError("The scenarios or validation limits have changed")
    current = program.grip_settings or gradual_grip_settings(program.cell_version)
    return basis, current


def parameters(settings):
    return round(settings.grip_depth_mm, 2), round(settings.stroke_per_second, 2)


def proposed_settings(adjustment, previous, max_depth):
    depth, speed = parameters(adjustment)
    if not 0 < depth <= max_depth:
        raise ValueError("The suggested grip depth does not fit the part height")
    if (depth, speed) == parameters(previous):
        raise ValueError("The suggested grip settings are already in use")
    return GripSettings(
        grip_depth_mm=depth, stroke_per_second=speed,
        contact_hold_s=previous.contact_hold_s, timeout_s=previous.timeout_s,
    )


async def propose_grip_adjustment(jobs, store, job, provider):
    artifact_id = job.payload["artifact_id"]
    report, program = current_validation(jobs, store, job, artifact_id)
    basis, previous = baseline(report, program)
    max_depth = program.part_size_mm[2] - 2
    with jobs.db.connect() as conn:
        locale = json.loads(jobs.session_row(conn, job.session_id)["context_json"]).get("locale")
        prior_batches = conn.execute(
            """SELECT json_extract(payload_json,'$.value') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.completed'
                 AND json_extract(payload_json,'$.value.geometry_revision')=?
                 AND json_extract(payload_json,'$.value.cell_digest')=?
               ORDER BY seq DESC LIMIT 8""",
            (job.session_id, program.geometry_revision, basis["cell_digest"]),
        ).fetchall()
        previous_proposals = conn.execute(
            """SELECT json_extract(payload_json,'$.value.proposal') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.grip_proposed'
                 AND json_extract(payload_json,'$.value.geometry_revision')=?
                 AND json_extract(payload_json,'$.value.cell_digest')=?""",
            (job.session_id, program.geometry_revision, basis["cell_digest"]),
        ).fetchall()
    tried = {parameters(previous)}
    for row in previous_proposals:
        proposal = json.loads(row[0])
        tried.update(parameters(GripSettings.model_validate(proposal[key])) for key in ("previous_settings", "settings"))
    poses = {case.scenario_id: {"position": case.tray_position, "angle_deg": case.yaw_deg}
             for case in scenarios(program.cell_version)}
    diagnostics = [
        {"pickup": poses[row["scenario_id"]],
         **{key: row.get(key) for key in ("status", "diagnostic", "pad_gaps_mm", "centering")}}
        for row in report["results"]
    ]
    history = [{
        "profile": value.get("grip_profile"), "settings": value.get("grip_settings"),
        "passes": sum(result["status"] == "passed" for result in value["results"]),
    } for row in reversed(prior_batches) if (value := json.loads(row[0]))["batch_id"] != report["batch_id"]]
    content = json.dumps({
        "part_size_mm": program.part_size_mm, "current_settings": previous.model_dump(mode="json"),
        "maximum_grip_depth_mm": max_depth, "tried_depth_and_speed": sorted(tried),
        "validation_limits": profile().model_dump(mode="json"), "scenarios": diagnostics, "previous_validations": history,
    }, allow_nan=False)
    language = "German" if locale == "de" else "English"
    jobs.stage(job, "propose_grip")
    response = await run_agent(provider, f"{PROMPT} Explain the proposal in {language}.", content, (),
                               result_schema=GripAdvice, audit=job_audit(jobs, job))
    advice = GripAdvice.model_validate(response.output)
    context = {
        "artifact_id": artifact_id, "batch_id": report["batch_id"], "geometry_revision": program.geometry_revision,
        **basis,
    }
    if advice.adjustment is None:
        return Publication(events=({"type": "CUSTOM", "name": "simulation.grip_advice", "value": {
            **context, "outcome": advice.outcome, "reason": advice.reason,
        }},))
    settings = proposed_settings(advice.adjustment, previous, max_depth)
    if parameters(settings) in tried:
        raise ValueError("The suggested grip settings were already proposed for this part")
    proposal = {
        "proposal_id": job.id, "origin": "ai", "grip_profile": "gradual",
        "grip_depth_mm": settings.grip_depth_mm, "reason": advice.reason,
        "previous_settings": previous.model_dump(mode="json"), "settings": settings.model_dump(mode="json"),
    }
    return Publication(events=({"type": "CUSTOM", "name": "simulation.grip_proposed", "value": {
        **context, "proposal": proposal,
    }},))


def approved_proposal(jobs, job, action, report, program):
    basis, previous = baseline(report, program)
    with jobs.db.connect() as conn:
        row = conn.execute(
            """SELECT json_extract(payload_json,'$.value') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.grip_proposed'
                 AND json_extract(payload_json,'$.value.artifact_id')=?
               ORDER BY seq DESC LIMIT 1""", (job.session_id, action.artifact_id),
        ).fetchone()
        rejected = conn.execute(
            """SELECT 1 FROM events WHERE session_id=? AND json_extract(payload_json,'$.name')='simulation.correction'
                 AND json_extract(payload_json,'$.value.proposal_id')=?
                 AND json_extract(payload_json,'$.value.decision')='reject' LIMIT 1""",
            (job.session_id, action.proposal_id),
        ).fetchone()
    if row is None or rejected:
        raise ValueError("The AI adjustment is no longer pending")
    recorded = json.loads(row[0])
    proposal = recorded["proposal"]
    if (proposal["proposal_id"] != action.proposal_id
            or any(recorded.get(key) != value for key, value in basis.items())
            or GripSettings.model_validate(proposal["previous_settings"]) != previous):
        raise ValueError("The AI adjustment belongs to a different validation")
    settings = GripSettings.model_validate(proposal["settings"])
    adjustment = GripAdjustment(grip_depth_mm=settings.grip_depth_mm, stroke_per_second=settings.stroke_per_second)
    if settings != proposed_settings(adjustment, previous, program.part_size_mm[2] - 2):
        raise ValueError("The AI adjustment changed the contact hold or closure timeout")
    return proposal, basis
