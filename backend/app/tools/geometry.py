import json
import shutil
from pathlib import Path

from backend.app.infra.cad_runner import run_cad_async
from backend.app.infra.settings import ROOT
from backend.app.storage.artifacts import ArtifactStore
from backend.app.storage.jobs import Job, Jobs
from backend.app.workflows.publish import Publication


def cad_directories(store: ArtifactStore, job: Job, name: str):
    attempt = store.attempt_dir(job.id, job.attempt) / name
    input_dir = attempt / "in"
    output_dir = attempt / "out"
    input_dir.mkdir(parents=True)
    output_dir.mkdir(parents=True)
    return input_dir, output_dir


def copy_runner(input_dir: Path, script: str):
    shutil.copyfile(ROOT / "runners/cad" / script, input_dir / script)


async def preview_step(jobs: Jobs, store: ArtifactStore, job: Job) -> Publication:
    source = jobs.artifact(job.session_id, job.payload["artifact_id"])
    if source["kind"] != "step":
        raise ValueError("Source must be a STEP file")
    input_dir, output_dir = cad_directories(store, job, "preview")
    shutil.copyfile(store.path(source["path"]), input_dir / "source.step")
    copy_runner(input_dir, "import_step.py")
    (input_dir / "manifest.json").write_text(json.dumps({"revision_id": source["revision"]}))
    await run_cad_async(input_dir, output_dir, "import_step.py")
    output = output_dir / "result.json"
    data = read_json_output(output)
    if "error" in data:
        raise ValueError(data["error"])
    artifact = store.seal(output, source["revision"], "mesh")
    return Publication((artifact,), events=(
        {"type": "CUSTOM", "name": "mesh.ready", "value": {
            "artifact_id": artifact.id, "source_id": source["id"], "revision_id": source["revision"],
        }},
    ))


def read_json_output(path: Path) -> dict:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Missing or oversized CAD result")
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Invalid CAD result")
    return value


def approved_variant_mesh(jobs, store, session_id, revision):
    """Select the CAD mesh sealed with the approved variant revision."""
    with jobs.db.connect() as conn:
        review = conn.execute(
            """SELECT artifact_ids_json FROM reviews WHERE session_id=? AND revision=?
               AND kind='variant_drawing' AND decision='accept' ORDER BY rowid DESC LIMIT 1""",
            (session_id, revision),
        ).fetchone()
    if review is None:
        return None
    ids = json.loads(review["artifact_ids_json"])
    for item in ids:
        row = jobs.artifact(session_id, item)
        if row["kind"] == "mesh" and row["revision"] == revision:
            payload = store.path(row["path"]).read_bytes()
            return json.loads(payload)
    return None
