import asyncio
import unittest

from backend.app.agents.director.dispatch import Supervisor, dispatch
from backend.app.workflows.ports import Assignment, SpecialistResult
from backend.app.workflows.reviews import (
    PendingReview,
    ReviewDecision,
    apply_human_decision,
    validate_assignment,
)


class RecordingSpecialist:
    def __init__(self):
        self.calls = []

    async def run(self, assignment):
        self.calls.append(assignment)
        return SpecialistResult(assignment.job_id, assignment.source_revision, "needs_input")


class DirectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.assignment = Assignment("j1", "r1", ("original-step",), "edit_parameter")
        self.cad = RecordingSpecialist()
        self.rules = RecordingSpecialist()
        self.specialists = {"cad": self.cad, "reglas": self.rules}

    async def test_edit_delegates_only_to_cad(self):
        approved = "r1"
        validate_assignment("cad", self.assignment, approved)
        result = await dispatch("cad", self.assignment, self.specialists)
        self.assertEqual(self.cad.calls, [self.assignment])
        self.assertEqual(self.rules.calls, [])
        self.assertEqual((result.status, result.source_revision), ("needs_input", approved))

    async def test_unknown_role_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown specialist"):
            await dispatch("unexpected", self.assignment, self.specialists)

    async def test_cancel_active_specialist(self):
        started = asyncio.Event()
        stopped = asyncio.Event()

        class SlowCAD:
            async def run(self, assignment):
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    stopped.set()

        supervisor = Supervisor()
        task = asyncio.create_task(supervisor.run("cad", self.assignment, {"cad": SlowCAD()}))
        await asyncio.wait_for(started.wait(), timeout=1)
        self.assertTrue(supervisor.cancel("j1"))
        self.assertEqual((await asyncio.wait_for(task, timeout=1)).status, "cancelled")
        self.assertTrue(stopped.is_set())
        self.assertFalse(supervisor.cancel("j1"))

    async def test_mismatched_result_is_rejected(self):
        class WrongRevision:
            async def run(self, assignment):
                return SpecialistResult(assignment.job_id, "stale", "completed")

        with self.assertRaisesRegex(ValueError, "different assignment"):
            await dispatch("cad", self.assignment, {"cad": WrongRevision()})

    async def test_cancel_discards_a_late_result(self):
        started = asyncio.Event()

        class LateCAD:
            async def run(self, assignment):
                started.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    return SpecialistResult(
                        assignment.job_id, assignment.source_revision, "completed", ("late",)
                    )

        supervisor = Supervisor()
        task = asyncio.create_task(supervisor.run("cad", self.assignment, {"cad": LateCAD()}))
        await asyncio.wait_for(started.wait(), timeout=1)
        supervisor.cancel("j1")
        result = await asyncio.wait_for(task, timeout=1)
        self.assertEqual((result.status, result.artifact_ids), ("cancelled", ()))

    def test_edit_and_review_require_current_revision(self):
        with self.assertRaises(ValueError):
            validate_assignment("cad", self.assignment, "stale")
        review = PendingReview("review", "r2", ("solid", "drawing"))
        with self.assertRaises(ValueError):
            apply_human_decision(review, ReviewDecision("review", "r1", "accept"), "r1")
        self.assertEqual(
            apply_human_decision(review, ReviewDecision("review", "r2", "reject"), "r1"),
            "r1",
        )
        self.assertEqual(
            apply_human_decision(review, ReviewDecision("review", "r2", "accept"), "r1"),
            "r2",
        )
