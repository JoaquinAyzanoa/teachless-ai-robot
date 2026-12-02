import json
import shutil
import xml.etree.ElementTree as ET
from dataclasses import replace

from backend.app.domain.drawing import DrawingMap
from backend.app.infra.cad_runner import run_cad_async
from backend.app.tools.geometry import cad_directories, copy_runner, read_json_output
from backend.app.workflows.publish import Publication


async def generate_drawing(store, job, model, revision, name="drawing"):
    inputs, outputs = cad_directories(store, job, name)
    for filename in ("draw_model.py", "inspect_shape.py", "import_step.py"):
        copy_runner(inputs, filename)
    shutil.copyfile(model, inputs / "model.step")
    (inputs / "manifest.json").write_text(json.dumps({"revision_id": revision}))
    await run_cad_async(inputs, outputs, "draw_model.py")
    svg_path, map_path = outputs / "drawing.svg", outputs / "drawing-map.json"
    layout = DrawingMap.model_validate(read_json_output(map_path))
    root = ET.parse(svg_path).getroot()
    ids = [node.get("id") for node in root.iter() if node.get("id")]
    mapped = [dimension.dimension_id for dimension in layout.dimensions]
    if layout.revision_id != revision:
        raise ValueError("Invalid drawing revision")
    if any(ids.count(identifier) != 1 for identifier in mapped):
        raise ValueError("Dimension is missing in the drawing")
    return store.seal(svg_path, revision, "drawing"), store.seal(map_path, revision, "drawing_map")


async def original_review(store, job, result):
    evidence = result.events[0]["value"]
    model = next(a for a in result.artifacts if a.id == evidence["step"])
    drawing, mapping = await generate_drawing(store, job, store.path(model.path), model.revision)
    value = {"revision_id": model.revision, "source_id": evidence["source_id"],
             "drawing_id": drawing.id, "mapping_id": mapping.id, "mesh_id": evidence["mesh"]}
    if job.operation == "chat":
        value.update(auto_open=True, requested_in_chat=True)
    return replace(
        result, artifacts=(*result.artifacts, drawing, mapping), review_kind="original_drawing",
        events=(*result.events, {"type": "CUSTOM", "name": "drawing.ready", "value": value}),
    )


async def redraw_sheet(jobs, store, job):
    original_id = job.payload["artifact_id"]
    original = jobs.artifact(job.session_id, original_id)
    with jobs.db.connect() as conn:
        step = conn.execute(
            "SELECT path FROM artifacts WHERE session_id=? AND revision=? AND kind='step'",
            (job.session_id, original["revision"]),
        ).fetchone()
    if original["kind"] != "drawing" or step is None:
        raise ValueError("The drawing's solid could not be found")
    drawing, mapping = await generate_drawing(store, job, store.path(step["path"]), original["revision"])
    return Publication(artifacts=(drawing, mapping), events=(
        {"type": "CUSTOM", "name": "drawing.sheet_ready", "value": {
            "original_id": original_id, "drawing_id": drawing.id, "mapping_id": mapping.id,
        }},
    ))
