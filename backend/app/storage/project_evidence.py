import json

from neo4j.exceptions import Neo4jError, ServiceUnavailable

from backend.app.storage.jobs import encode


def grip_procedure_evidence(batch_key, proposal):
    procedure = proposal["procedure"]
    source = procedure["source"]
    procedure_key = f"procedure:{procedure['cell_version']}:{procedure['id']}:{procedure['revision']}"
    source_key = f"{procedure_key}:source"
    return [
        (procedure_key, "RecoveryProcedure", {
            "label": "Gradual grip", "revision": procedure["revision"], "cell_version": procedure["cell_version"],
            "reason": proposal["reason"], "value_mm": proposal["grip_depth_mm"], **procedure["settings"],
        }),
        (source_key, "ProcedureSource", {
            "label": source["kind"], "source_kind": source["kind"], "reference": source["reference"],
            "reason": source["detail"],
        }),
    ], [(batch_key, "SUGGESTS", procedure_key), (procedure_key, "SUPPORTED_BY", source_key)]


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
    if policy := data.get("policy_id"):
        frame = point["frame_id"]
        frame_scope = f"{session_id}:{data['geometry_revision']}" if frame == "part" else policy
        frame_key = f"frame:{frame_scope}:{frame}"
        policy_key = f"policy:{policy}"
        nodes.extend([
            (frame_key, "Frame", {"label": frame}),
            (policy_key, "Policy", {"label": policy, "reason": "Fixed reference cell configuration"}),
        ])
        edges.extend([(point_key, "IN_FRAME", frame_key), (key, "GOVERNED_BY", policy_key)])
        if checks := data.get("capability_checks"):
            geometry_key = f"part:{session_id}:{data['geometry_revision']}"
            nodes.append((geometry_key, "PartRevision", {
                "label": data["geometry_revision"], "revision": data["geometry_revision"],
                "artifact_id": data["geometry_report_id"],
            }))
            for check in checks:
                check_key = f"{key}:{check['constraint']}:{check['scenario_id']}"
                nodes.append((check_key, "CapabilityCheck", {
                    **check, "label": check["constraint"], "revision": revision, "cell_version": data["cell_version"],
                }))
                edges.extend([(point_key, "CHECKED_BY", check_key), (check_key, "GOVERNED_BY", policy_key),
                              (check_key, "CHECKS_GEOMETRY", geometry_key)])
    if correction := data.get("correction"):
        grip = correction.get("grip_profile") == "gradual"
        correction_key = f"decision:{session_id}:{revision}:{'grip' if grip else 'transfer'}"
        batch_key = f"batch:{session_id}:{correction['batch_id']}"
        nodes.extend([
            (correction_key, "Decision", {
                "label": ("Grip correction approved" if grip else "Updated cell selected"
                          if correction.get("decision") == "revalidate" else "Transfer correction approved"),
                "reason": correction.get("reason"),
                "value_mm": correction.get("grip_depth_mm" if grip else "transfer_height_mm"), "revision": revision,
                **({"origin": "ai", "proposal_id": correction["proposal_id"], **correction["settings"]}
                   if correction.get("origin") == "ai" else {}),
            }),
            (batch_key, "SimulationBatch", {
                "label": correction["batch_id"], "artifact_id": correction.get("artifact_id"),
            }),
        ])
        edges.extend([(key, "SUPPORTED_BY", correction_key),
                      (correction_key, "SUPPORTED_BY", batch_key)])
        if grip and correction.get("procedure"):
            procedure_nodes, procedure_edges = grip_procedure_evidence(batch_key, correction)
            nodes.extend(procedure_nodes)
            edges.extend(procedure_edges)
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
        geometry_revision = data["geometry_revision"]
        geometry_key = f"part:{session_id}:{geometry_revision}"
        if dimension := data.get("drawing_dimensions", {}).get(field):
            feature = dimension["feature_id"]
            feature_key = f"{geometry_key}:feature:{feature}"
            param_key = f"{feature_key}:{dimension['parameter_id']}"
            dim_key = f"{geometry_key}:dimension:{dimension['dimension_id']}"
            nodes.extend([
                (dim_key, "Dimension", {
                    "label": field, "dimension_id": dimension["dimension_id"],
                    "view": dimension["view_id"], "value_mm": dimension["value_mm"],
                    "previous_mm": explanation["original_inputs"].get(field),
                    "revision": geometry_revision, "artifact_id": dimension["artifact_id"],
                    "mapping_id": dimension["mapping_id"],
                }),
                (param_key, "Parameter", {"label": dimension["parameter_id"], "value_mm": value}),
                (feature_key, "Feature", {"label": feature}),
                (geometry_key, "PartRevision", {
                    "label": geometry_revision, "revision": geometry_revision,
                    "artifact_id": data["geometry_report_id"],
                }),
            ])
            edges.extend([
                (key, "USED", dim_key), (dim_key, "MEASURES", param_key),
                (param_key, "PARAMETER_OF", feature_key), (feature_key, "IN_REVISION", geometry_key),
            ])
        else:
            measurement_key = f"measure:{session_id}:{geometry_revision}:{field}"
            nodes.append((measurement_key, "Measurement", {
                "label": field, "value_mm": value, "revision": geometry_revision,
                "artifact_id": data["geometry_report_id"],
            }))
            edges.append((key, "USED", measurement_key))
    for sample in entry.get("train", []) + entry.get("holdout", []):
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
    if kind == "grip_proposal":
        batch_id = payload["batch_id"]
        batch_key = f"batch:{payload['session_id']}:{batch_id}"
        nodes, edges = grip_procedure_evidence(batch_key, payload["proposal"])
        nodes.append((batch_key, "SimulationBatch", {"label": batch_id, "artifact_id": payload["artifact_id"]}))
        return nodes, edges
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
