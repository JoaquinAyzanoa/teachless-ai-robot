import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import Field

from backend.app.agents.reglas.recovery import grip_adjustment_command_id
from backend.app.api.catalog import ProgramSelection, service_jobs
from backend.app.domain.geometry import Contract, Identifier
from backend.app.domain.program import CorrectRule
from backend.app.domain.rules import ReviewRules
from backend.app.domain.sketch import SketchAnswers
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Conflict, encode
from backend.app.workflows.edit_selection import EditRequest
from backend.app.workflows.reference_playback import ReferenceRefresh, refresh_inputs
from backend.app.workflows.release import ReleaseDecision, decide as decide_release
from backend.app.workflows.validate_batch import SimulationBatchRequest, SimulationCorrection

router = APIRouter(prefix="/api/v1/sessions")


class Command(Contract):
    command_id: Identifier
    kind: Literal["chat", "status_probe", "cancel", "retry", "review", "locale", "select_program", "answer_fields", "edit_parameter", "editing_decision", "review_rules", "correct_rule", "refresh_reference", "correct_simulation", "propose_grip_adjustment", "release"]
    payload: dict
    revision_id: Identifier | None = None


class Chat(Contract):
    message: str = Field(min_length=1, max_length=12000)
    artifact_id: Identifier | None = None


class TargetJob(Contract):
    job_id: Identifier


class Review(Contract):
    review_id: Identifier
    revision_id: Identifier
    decision: Literal["accept", "reject", "comment"]
    comment: str | None = Field(None, max_length=4000)


class Locale(Contract):
    locale: Literal["en", "de"]


class EditingDecision(Contract):
    decision: Literal["keep_editing", "finish"]


class StatusProbe(Contract):
    seconds: Annotated[float, Field(ge=0, le=30)] = 1


@router.post("/{session_id}/commands", status_code=202)
def command(session_id: str, value: Command):
    jobs = service_jobs()
    try:
        match value.kind:
            case "cancel":
                target = TargetJob.model_validate(value.payload)
                return {"state": jobs.cancel(session_id, target.job_id)}
            case "retry":
                target = TargetJob.model_validate(value.payload)
                return {"state": jobs.retry(session_id, target.job_id)}
            case "review":
                review = Review.model_validate(value.payload)
                if value.revision_id != review.revision_id:
                    raise ValueError("Review and command revisions differ")
                return {"active_revision": jobs.decide(
                    session_id, review.review_id, review.revision_id, review.decision,
                    review.comment,
                )}
            case "editing_decision":
                editing = EditingDecision.model_validate(value.payload)
                if value.revision_id is None:
                    raise ValueError("An approved variant revision is required")
                return {"job_id": jobs.decide_editing(session_id, value.revision_id, editing.decision)}
            case "locale":
                locale = Locale.model_validate(value.payload).locale
                with jobs.db.transaction() as conn:
                    context = json.loads(jobs.session_row(conn, session_id)["context_json"])
                    context["locale"] = locale
                    conn.execute("UPDATE sessions SET context_json=? WHERE id=?",
                                 (encode(context), session_id))
                return {"locale": locale}
            case "select_program":
                selection = ProgramSelection.model_validate(value.payload).resolve()
                with jobs.db.transaction() as conn:
                    context = json.loads(jobs.session_row(conn, session_id)["context_json"])
                    context.update(selection)
                    conn.execute("UPDATE sessions SET context_json=? WHERE id=?", (encode(context), session_id))
                    seq = jobs.event(conn, session_id, {
                        "type": "CUSTOM", "name": "session.selection", "value": selection,
                    })
                return {"selection": selection, "seq": seq}
            case "chat":
                chat = Chat.model_validate(value.payload)
                if not chat.message.strip():
                    raise ValueError("Enter a message")
                source = jobs.artifact(session_id, chat.artifact_id) if chat.artifact_id else None
                with jobs.db.transaction() as conn:
                    job_id = jobs.enqueue(conn, session_id, value.command_id, "chat", chat.model_dump(), value.revision_id)
                    if source is not None and source["kind"] == "step":
                        jobs.enqueue(conn, session_id, f"step-playback:{source['id']}", "prepare_step_simulation",
                                     {"artifact_id": source["id"]}, None)
                return {"job_id": job_id}
            case "release":
                decision = ReleaseDecision.model_validate(value.payload)
                if value.revision_id != decision.candidate_revision:
                    raise ValueError("Decision does not match the program revision")
                return {"release_id": decide_release(
                    jobs, ArtifactStore(ServiceSettings().data_dir), session_id, decision)}
            case "correct_simulation":
                correction = SimulationCorrection.model_validate(value.payload)
                jobs.artifact(session_id, correction.artifact_id)
                payload = correction.model_dump(mode="json")
            case "propose_grip_adjustment":
                target = SimulationBatchRequest.model_validate(value.payload)
                if jobs.artifact(session_id, target.artifact_id)["kind"] != "simulation_batch":
                    raise ValueError("Expected a simulation batch")
                return {"job_id": jobs.submit(
                    session_id, grip_adjustment_command_id(target.artifact_id), value.kind,
                    target.model_dump(mode="json"), value.revision_id,
                )}
            case "refresh_reference":
                target = ReferenceRefresh.model_validate(value.payload)
                operation, payload = refresh_inputs(jobs, session_id, target.artifact_id)
                revision = None if operation == "prepare_step_simulation" else value.revision_id
                return {"job_id": jobs.submit(session_id, value.command_id, operation, payload, revision)}
            case "correct_rule":
                correction = CorrectRule.model_validate(value.payload)
                jobs.artifact(session_id, correction.rule_set_id)
                payload = correction.model_dump(mode="json")
            case "review_rules":
                review = ReviewRules.model_validate(value.payload)
                jobs.artifact(session_id, review.artifact_id)
                payload = review.model_dump(mode="json")
            case "edit_parameter":
                if value.revision_id is None:
                    raise ValueError("Approve the original drawing before editing")
                request = EditRequest.model_validate(value.payload)
                row = jobs.artifact(session_id, request.mapping_id)
                if row["kind"] != "drawing_map" or row["revision"] != value.revision_id:
                    raise Conflict("Selection belongs to another drawing revision")
                payload = request.model_dump(mode="json")
            case "answer_fields":
                answers = SketchAnswers.model_validate(value.payload)
                jobs.artifact(session_id, answers.artifact_id)
                payload = answers.model_dump(mode="json")
            case "status_probe":
                payload = StatusProbe.model_validate(value.payload).model_dump()
        return {"job_id": jobs.submit(
            session_id, value.command_id, value.kind, payload, value.revision_id,
        )}
    except Conflict as error:
        with jobs.db.connect() as conn:
            revision = jobs.session_row(conn, session_id)["active_revision"]
        raise HTTPException(409, {"message": str(error), "active_revision": revision}) from error
    except KeyError as error:
        raise HTTPException(404, "Session, job, review or artifact not found") from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
