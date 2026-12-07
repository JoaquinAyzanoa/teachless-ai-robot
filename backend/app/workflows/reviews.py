"""Revision guards used before dispatch and when recording human decisions."""

from dataclasses import dataclass
from typing import Literal

from backend.app.workflows.ports import Assignment, Role


def validate_assignment(
    role: Role, assignment: Assignment, authorized_revision: str | None,
) -> None:
    if assignment.operation == "edit_parameter" and (
        role != "cad" or assignment.source_revision != authorized_revision
    ):
        raise ValueError("Editing requires CAD and the current editable revision")


@dataclass(frozen=True)
class PendingReview:
    review_id: str
    revision_id: str
    artifact_ids: tuple[str, ...]


@dataclass(frozen=True)
class ReviewDecision:
    review_id: str
    revision_id: str
    decision: Literal["accept", "reject", "comment"]


def apply_human_decision(
    review: PendingReview, action: ReviewDecision, approved_revision: str | None,
) -> str | None:
    if (action.review_id, action.revision_id) != (review.review_id, review.revision_id):
        raise ValueError("Decision does not match the pending revision")
    if action.decision not in ("accept", "reject", "comment"):
        raise ValueError("Unknown decision")
    return review.revision_id if action.decision == "accept" else approved_revision
