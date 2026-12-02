import json

from neo4j.exceptions import Neo4jError, ServiceUnavailable

from backend.app.storage.jobs import encode


def calculation(key, data):
    point = data["point"]
    revision = data["candidate_revision"]
    session_id = data["session_id"]
    point_key = f"point:{session_id}:{revision}:{point['point_id']}"
    explanation = data["explanation"]
    nodes = [
        (point_key, "Point", {"label": point["point_id"], "revision": revision,
                              "session_id": session_id, "frame": point["frame_id"],
                              "xyz_mm": point["xyz_mm"]}),
        (key, "Calculation", {"label": explanation.get("target", "Preserved point"),
                              "previous_mm": explanation.get("previous_mm"),
                              "value_mm": explanation.get("value_mm"),
                              "reason": explanation.get("reason"),
                              "revision": revision}),
    ]
    edges = [(point_key, "DERIVED_FROM", key)]
    if not (entry := explanation.get("entry")):
        return nodes, edges
    rule = entry["rule"]
    rule_key = f"rule:{session_id}:{data['rule_set_id']}:{rule['rule_id']}:{rule['rule_revision']}"
    decision_key = f"decision:{rule_key}"
    nodes.extend([
        (rule_key, "Rule", {"label": rule["rule_id"], "revision": rule["rule_revision"],
                            "formula": encode(rule["expr"]), "reason": rule["explanation"]}),
        (decision_key, "Decision", {"label": "Rule approved", "reason": entry["decision"].get("reason")}),
    ])
    edges.extend([(key, "APPLIED", rule_key), (rule_key, "SUPPORTED_BY", decision_key)])
    for field, value in explanation["inputs"].items():
        measurement_key = f"measure:{session_id}:{data['geometry_revision']}:{field}"
        nodes.append((measurement_key, "Measurement", {
            "label": field, "value_mm": value, "revision": data["geometry_revision"],
            "artifact_id": data["geometry_report_id"],
        }))
        edges.append((key, "USED", measurement_key))
    for sample in entry["train"] + entry["holdout"]:
        historical_key = f"history:{rule_key}:{sample['program_id']}:{sample['program_revision']}"
        nodes.append((historical_key, "HistoricalProgram", {
            "label": sample["program_id"], "revision": sample["program_revision"],
            "value_mm": sample["observed_mm"], "expected_mm": sample["expected_mm"],
            "passed": sample["passed"], "context": sample["context"],
        }))
        edges.append((rule_key, "SUPPORTED_BY", historical_key))
    return nodes, edges


def evidence_payload(db, key, payload):
    kind = payload["kind"]
    if kind == "calculation":
        return calculation(key, payload)
    if kind == "source_event":
        with db.connect() as conn:
            event = conn.execute("SELECT payload_json FROM events WHERE session_id=? AND seq=?",
                                 (payload["session_id"], payload["seq"])).fetchone()
        if event is None:
            raise ValueError("Evidence event is missing")
        detail = json.loads(event["payload_json"])
        value = detail.get("value", {})
        return [(key, "SourceEvent", {
            "label": detail.get("name", detail["type"]), "session_id": payload["session_id"],
            "revision": payload["revision_id"], "seq": payload["seq"],
            "detail": encode(value), "artifact_id": value.get("geometry_report"),
        })], []
    if kind == "memory" or ("memory_id" in payload and "evidence_keys" in payload):
        return [(key, "AgentMemory", {
            "label": payload["summary"], "session_id": payload["session_id"],
            "cell_id": payload["cell_id"], "revision": payload["revision_id"],
            "role": payload["role"],
        })], [(key, "GROUNDED_IN", source) for source in set(payload["evidence_keys"])]
    if kind == "assignment":
        return [(key, "Assignment", {
            "label": payload["role"], "session_id": payload["session_id"],
            "revision": payload["revision_id"],
        })], [(key, "CONSULTED", memory) for memory in payload["memory_ids"]]
    raise ValueError("Unknown evidence projection type")


def project_pending(db, graph, limit=30):
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT * FROM evidence_outbox WHERE delivered=0
               ORDER BY CASE json_extract(payload_json,'$.kind')
               WHEN 'source_event' THEN 0 WHEN 'memory' THEN 1 ELSE 2 END, rowid LIMIT ?""",
            (limit,),
        ).fetchall()
    if not rows:
        return 0
    graph.install()
    count = 0
    for row in rows:
        key = row["projection_key"]
        try:
            graph.project(*evidence_payload(db, key, json.loads(row["payload_json"])))
        except ValueError:
            continue
        with db.transaction() as conn:
            conn.execute("UPDATE evidence_outbox SET delivered=1 WHERE projection_key=?", (key,))
        count += 1
    return count


async def project_loop(db, graph):
    import asyncio

    while True:
        try:
            await asyncio.to_thread(project_pending, db, graph)
        except (Neo4jError, ServiceUnavailable, OSError):
            await asyncio.sleep(2)
        else:
            await asyncio.sleep(.5)
