import json
from uuid import uuid4

import pytest
from neo4j.exceptions import ServiceUnavailable

from backend.app.domain.memory import MemoryObservation
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.agent_memory import record
from backend.app.storage.db import Database
from backend.app.storage.graph import Graph
from backend.app.storage.jobs import Jobs, encode
from backend.app.storage.project_evidence import calculation, project_pending
from backend.app.workflows.compile_candidate import candidate
from backend.app.workflows.reference_playback import reference_rules


def test_graph_replays_versioned_points_and_links_memory_to_original_event(tmp_path):
    graph = Graph(ServiceSettings().bolt_uri)
    try:
        try:
            graph.driver.verify_connectivity()
        except (ServiceUnavailable, OSError):
            pytest.skip("Start the local Neo4j instance to run this integration test")
        jobs = Jobs(Database(tmp_path / "session.sqlite"))
        session = jobs.create_session({"cell_version": "cell-v1"}, revision="v1")
        prefix = uuid4().hex
        source_key = f"event:{session}:1"
        memory_id = f"memory:{prefix}"
        with jobs.db.transaction() as conn:
            seq = jobs.event(conn, session, {"type": "CUSTOM", "name": "review.decided",
                                            "value": {"revision_id": "v1"}})
            record(conn, MemoryObservation(
                memory_id=memory_id, source_event_seq=seq, session_id=session, cell_id="cell-v1",
                role="director", revision_id="v1", kind="decision", subject_id="drawing",
                summary="The technician approved the drawing", evidence_keys=(source_key,),
            ))
        assert project_pending(jobs.db, graph) == 0
        with jobs.db.transaction() as conn:
            conn.execute("INSERT INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
                         (source_key, encode({"kind": "source_event", "session_id": session,
                                              "revision_id": "v1", "seq": seq})))
            for revision in ("c1", "c2"):
                payload = {"kind": "calculation", "session_id": session, "candidate_revision": revision,
                           "point": {"point_id": "safe", "frame_id": "home", "xyz_mm": [0, 0, 0]},
                           "explanation": {"reason": f"Reference {revision} held fixed"}}
                conn.execute("INSERT INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
                             (f"calculation:{session}:{revision}:safe", json.dumps(payload)))
        assert project_pending(jobs.db, graph) == 4
        with jobs.db.transaction() as conn:
            conn.execute("UPDATE evidence_outbox SET delivered=0")
        assert project_pending(jobs.db, graph) == 4
        view = graph.read(memory_id)
        assert len(view["edges"]) == 1
        assert view["edges"][0]["label"] == "GROUNDED_IN"
        assert {n["id"] for n in view["nodes"]} == {memory_id, source_key}
        for revision in ("c1", "c2"):
            version = graph.read(f"point:{session}:{revision}:safe")
            assert len(version["nodes"]) == 2 and len(version["edges"]) == 1
            assert {n["revision"] for n in version["nodes"]} == {revision}
    finally:
        graph.close()


def test_program_evidence_links_only_dependencies_to_exact_drawing_dimensions():
    size = {"part.length": 120, "part.width": 40, "part.height": 16}
    program, _, explanations = candidate("set", "approved-variant", reference_rules(), size)
    point = next(p for p in program.points if p.point_id == "tray_approach")
    drawing = {
        field: {"dimension_id": f"dim-{name}", "feature_id": "body", "parameter_id": name,
                "view_id": "front", "value_mm": value, "artifact_id": "svg", "mapping_id": "map"}
        for field, value in size.items() for name in [field.split(".")[1]]
    }
    nodes, edges = calculation("calc", {
        "point": point.model_dump(mode="json"), "session_id": "s", "candidate_revision": program.revision,
        "geometry_revision": program.geometry_revision, "rule_set_id": program.rule_set_id,
        "geometry_report_id": "geometry", "drawing_dimensions": drawing,
        "policy_id": "known-policy", "explanation": explanations[point.point_id],
    })
    dim, = [properties for _, label, properties in nodes if label == "Dimension"]
    assert (dim["dimension_id"], dim["artifact_id"], dim["revision"]) == ("dim-height", "svg", "approved-variant")
    assert {"MEASURES", "PARAMETER_OF", "IN_REVISION", "IN_FRAME", "GOVERNED_BY"} <= {
        relation for _, relation, _ in edges
    }
