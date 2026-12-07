import json
from dataclasses import replace

from backend.app.domain.sketch import Numeric, Sketch, Through, Unknown
from backend.app.tools.geometry import read_json_output
from backend.app.tools.sketch import sketch_publication
from backend.app.workflows.publish import Publication


def clarify_sketch(jobs, store, job, sketch_id):
    source = jobs.artifact(job.session_id, sketch_id)
    payload = read_json_output(store.path(source["path"]))
    with jobs.db.connect() as conn:
        session = jobs.session_row(conn, job.session_id)
        if (session["active_revision"] != job.source_revision
                or jobs.latest_upload(conn, job.session_id) != payload["source_id"]
                or jobs.latest_sketch(conn, job.session_id, payload["source_id"]) != sketch_id):
            return None
        reconstruction = conn.execute(
            """SELECT json_extract(payload_json,'$.value') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='cad.reconstructed'
                 AND json_extract(payload_json,'$.value.source_id')=? ORDER BY seq DESC LIMIT 1""",
            (job.session_id, sketch_id),
        ).fetchone()
        if not reconstruction or (result := json.loads(reconstruction[0])).get("passed") is not False:
            return None
        earlier_cards = conn.execute(
            """SELECT json_extract(payload_json,'$.value.missing') FROM events
               WHERE session_id=? AND json_extract(payload_json,'$.name')='sketch.ready'
                 AND json_extract(payload_json,'$.value.source_id')=?
                 AND json_extract(payload_json,'$.value.image_id')=? ORDER BY seq""",
            (job.session_id, payload["source_id"], payload["image_id"]),
        ).fetchall()
    german = json.loads(session["context_json"]).get("locale") == "de"
    sketch = Sketch.model_validate(payload["sketch"])
    differences = {row["field_id"]: row for row in result["comparison"].get("discrepancies", [])
                   if row.get("field_id")}
    measured = {key: row for key, row in differences.items() if row.get("reason") == "measurement-difference"}
    pending = measured or differences
    fields = [field for field in sketch.observations if field.field_id in pending]
    if not fields:
        text = ("CAD konnte das Bauteil anhand dieser Skizze nicht prüfen. Können Sie eine Detailansicht "
                "oder die ursprüngliche STEP-Datei hochladen?" if german else
                "CAD could not verify the part from this sketch. Can you attach a detail view or the original STEP file?")
        return Publication(events=(question_event(text),))

    guides = {(field["field_id"], field["label"]): field["dimension_guide"]
              for card in earlier_cards for field in json.loads(card[0]) if field.get("dimension_guide")}
    missing = {
        field.field_id: Unknown.model_validate({
            **field.model_dump(include={"field_id", "feature_id", "label", "region"}),
            "kind": "unknown", "allow_through": isinstance(field, Through),
            "dimension_guide": guides.get((field.field_id, field.label)),
        }) for field in fields
    }
    lines = []
    for field in fields:
        actual = pending[field.field_id].get("actual_mm")
        if isinstance(field, Numeric) and isinstance(actual, (int, float)):
            before, after = f"{field.value_mm:g} mm", f"{actual:g} mm"
            lines.append(f"{field.label} · Im Auftrag steht {before}. CAD hat {after} gemessen." if german else
                         f"{field.label} · The recorded value is {before}. CAD measured {after}.")
        else:
            lines.append(f"{field.label} · CAD konnte dieses Maß nicht prüfen." if german else
                         f"{field.label} · CAD could not verify this measurement.")
    if len(fields) == 1:
        question = ("Welchen Wert und welche Bezugskante soll CAD für dieses Maß verwenden?" if german else
                    "What value and reference edge should CAD use for this dimension?")
    else:
        question = ("Welche Maße und Bezugskanten soll CAD verwenden?" if german else
                    "What measurements and reference edges should CAD use?")
    reply_hint = "Antworten Sie im Chat oder in der Karte." if german else "Reply here or in the card."
    corrected = Sketch(views=sketch.views, observations=tuple(missing.get(field.field_id, field) for field in sketch.observations))
    publication = sketch_publication(
        store, job, corrected, payload["image_id"], payload["source_id"], payload["image_size"],
        source["revision"], clarifies=sketch_id,
    )
    message = "\n".join((*lines, "", f"{question} {reply_hint}"))
    return replace(publication, events=(question_event(message), *publication.events))


def question_event(text):
    return {"type": "CUSTOM", "name": "chat.reply", "value": {
        "text": text, "author": "director", "clarification": True,
    }}
