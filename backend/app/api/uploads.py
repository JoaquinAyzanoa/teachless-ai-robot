import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, UnidentifiedImageError

from backend.app.api.catalog import service_jobs
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.artifacts import ArtifactStore

router = APIRouter(prefix="/api/v1/sessions")
MAX_BYTES = 24 * 1024 * 1024
MIMES = {"step": "model/step", "png": "image/png", "jpeg": "image/jpeg",
         "webp": "image/webp", "drawing": "image/svg+xml", "drawing_map": "application/json", "mesh": "application/json", "sketch": "application/json", "rule_proposals": "application/json", "rule_set": "application/json", "trajectory": "application/json", "part_binding": "application/json", "program_candidate": "application/json", "cad_proposal": "application/json"}


def identify(path: Path) -> str:
    with path.open("rb") as source:
        if source.read(64).lstrip().startswith(b"ISO-10303-21;"):
            return "step"
    try:
        with Image.open(path) as image:
            # A JPEG can carry auxiliary images and be identified by Pillow as MPO.
            image_format = "JPEG" if image.format == "MPO" else image.format
            if image_format not in ("PNG", "JPEG", "WEBP"):
                raise ValueError("Choose a STEP, PNG, JPEG or WebP file")
            image.verify()
            return image_format.lower()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Choose a valid STEP, PNG, JPEG or WebP file") from error


@router.post("/{session_id}/uploads", status_code=201)
def upload(session_id: str, file: UploadFile):
    jobs = service_jobs()
    store = ArtifactStore(ServiceSettings().data_dir)
    try:
        with jobs.db.connect() as conn:
            jobs.session_row(conn, session_id)
        with tempfile.TemporaryDirectory(dir=store.root) as directory:
            filename = Path(file.filename or "attachment").name
            path = Path(directory) / (filename if filename not in (".", "..") else "attachment")
            with path.open("wb") as target:
                total = 0
                while chunk := file.file.read(64 * 1024):
                    total += len(chunk)
                    if total > MAX_BYTES:
                        raise HTTPException(413, "Maximum file size is 24 MB")
                    target.write(chunk)
            kind = identify(path)
            artifact = store.seal(path, f"upload-{uuid4().hex}", kind)
        with jobs.db.transaction() as conn:
            jobs.insert_artifact(conn, session_id, artifact)
            value = {"artifact_id": artifact.id, "kind": kind, "filename": filename,
                     "revision_id": artifact.revision}
            jobs.event(conn, session_id, {"type": "CUSTOM", "name": "artifact.uploaded", "value": value})
            if kind == "step":
                jobs.enqueue(conn, session_id, f"preview:{artifact.id}", "preview_step",
                             {"artifact_id": artifact.id}, None)
        return value
    except KeyError as error:
        raise HTTPException(404, "Session not found") from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.get("/{session_id}/artifacts/{artifact_id}")
def artifact(session_id: str, artifact_id: str, presentation: bool = False):
    try:
        row = service_jobs().artifact(session_id, artifact_id)
        if row["kind"] in {"release_program", "replay_proof"}:
            raise KeyError(artifact_id)
        path = ArtifactStore(ServiceSettings().data_dir).path(row["path"])
    except (KeyError, FileNotFoundError, ValueError) as error:
        raise HTTPException(404, "Artifact not found") from error
    media_type = MIMES.get(row["kind"], "application/octet-stream")
    headers = {"X-Artifact-Revision": row["revision"], "X-Content-Type-Options": "nosniff"}
    if presentation and row["kind"] == "drawing":
        # Hide older sheet headings and revision fields from the presentation copy.
        root = ET.parse(path).getroot()
        text_nodes = root.findall("{*}text")
        revision = next((node for node in text_nodes if node.text == "REVISION"), None)
        hidden = [node for node in text_nodes if node.text == "GEOMETRY DRAWING"
                  or (revision is not None and node.get("x") == revision.get("x"))]
        if hidden:
            for node in hidden:
                root.remove(node)
            return Response(ET.tostring(root, encoding="utf-8"), media_type=media_type, headers=headers)
    return FileResponse(path, media_type=media_type, headers=headers)


@router.post("/{session_id}/drawings/{drawing_id}/refresh", status_code=202)
def refresh_drawing(session_id: str, drawing_id: str):
    jobs = service_jobs()
    try:
        row = jobs.artifact(session_id, drawing_id)
        if row["kind"] != "drawing":
            raise KeyError(drawing_id)
        job_id = jobs.submit(session_id, f"drawing-sheet:2:{drawing_id}", "redraw_sheet",
                             {"artifact_id": drawing_id}, None)
        return {"job_id": job_id}
    except KeyError as error:
        raise HTTPException(404, "Drawing not found") from error
