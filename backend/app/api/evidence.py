import json

from fastapi import APIRouter, HTTPException
from neo4j.exceptions import Neo4jError, ServiceUnavailable

from backend.app.api.catalog import service_jobs
from backend.app.infra.settings import ServiceSettings
from backend.app.storage.graph import Graph

router = APIRouter(prefix="/api/v1/sessions")


def graph_read(key):
    graph = Graph(ServiceSettings().bolt_uri)
    try:
        return graph.read(key)
    except (OSError, Neo4jError, ServiceUnavailable):
        return None
    finally:
        graph.close()


@router.get("/{session_id}/candidates/{revision}/points/{point_id}/evidence")
def point_evidence(session_id: str, revision: str, point_id: str):
    jobs = service_jobs()
    with jobs.db.connect() as conn:
        row = conn.execute(
            """SELECT delivered FROM evidence_outbox WHERE projection_key=?""",
            (f"calculation:{session_id}:{revision}:{point_id}",),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Point evidence not found")
    if row["delivered"]:
        data = graph_read(f"point:{session_id}:{revision}:{point_id}")
        if data:
            return {"status": "ready", **data}
    return {"status": "pending"}


@router.get("/{session_id}/memories/{memory_id}/evidence")
def memory_evidence(session_id: str, memory_id: str):
    jobs = service_jobs()
    with jobs.db.connect() as conn:
        try:
            session = jobs.session_row(conn, session_id)
        except KeyError as error:
            raise HTTPException(404, "Session not found") from error
        cell = json.loads(session["context_json"]).get("cell_version")
        row = conn.execute(
            """SELECT o.delivered FROM memory_observations m JOIN evidence_outbox o
               ON o.projection_key=m.memory_id WHERE m.memory_id=? AND
               (m.session_id=? OR (m.scope='cell' AND m.cell_id=?))""",
            (memory_id, session_id, cell),
        ).fetchone()
    if row is None:
        raise HTTPException(404, "Memory not found")
    data = graph_read(memory_id) if row["delivered"] else None
    return {"status": "ready", **data} if data else {"status": "pending"}
