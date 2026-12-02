import hashlib
import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from backend.app.api.catalog import service_jobs
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Conflict
from backend.app.tools.evidence_report import render
from backend.app.workflows.release import read_artifact

router = APIRouter(prefix="/api/v1/sessions")


def approved(jobs, session_id, release_id):
    with jobs.db.connect() as conn:
        row = conn.execute("SELECT * FROM releases WHERE id=? AND session_id=?",
                           (release_id, session_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Release not found")
    if row["decision"] != "accept":
        raise HTTPException(409, "Technician approval is required before download")
    return row


@router.get("/{session_id}/releases/{release_id}/program")
def download_program(session_id: str, release_id: str):
    jobs = service_jobs()
    entry = approved(jobs, session_id, release_id)
    row = jobs.artifact(session_id, entry["program_artifact_id"])
    try:
        path = ArtifactStore(ServiceSettings().data_dir).path(row["path"])
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, ValueError) as error:
        raise HTTPException(409, "Approved program file is unavailable") from error
    if row["digest"] != entry["digest"] or actual != entry["digest"]:
        raise HTTPException(409, "Program no longer matches approved bytes")
    return FileResponse(path, filename=f"{entry['candidate_revision']}.json", media_type="application/json",
                        headers={"X-Program-SHA256": actual, "Cache-Control": "no-store"})


@router.get("/{session_id}/releases/{release_id}/report")
def download_report(session_id: str, release_id: str, locale: Literal["en", "de"] = "en"):
    jobs = service_jobs()
    entry = approved(jobs, session_id, release_id)
    store = ArtifactStore(ServiceSettings().data_dir)
    try:
        batch = read_artifact(jobs, store, session_id, entry["batch_artifact_id"], "simulation_batch")
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    with jobs.db.connect() as conn:
        evidence = [
            json.loads(row[0]) for row in conn.execute(
                "SELECT payload_json FROM evidence_outbox WHERE projection_key LIKE ? ORDER BY projection_key",
                (f"calculation:{session_id}:{entry['candidate_revision']}:%",),
            )
        ]
    return HTMLResponse(render(locale, entry, batch, evidence), headers={
        "Content-Disposition": f'attachment; filename="{entry["candidate_revision"]}-{locale}-evidence.html"',
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
