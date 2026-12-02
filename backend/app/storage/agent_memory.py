"""Semvec projection reconstructed from evidence-backed SQLite observations."""

import json

import numpy as np
from semvec import SemvecConfig, SemvecState

from backend.app.domain.memory import MemoryObservation, MemoryRecall
from backend.app.infra.settings import SemvecSettings
from backend.app.storage.db import Database
from backend.app.storage.jobs import encode


def record(conn, observation: MemoryObservation) -> None:
    data = observation.model_dump(mode="json")
    keys = data.pop("evidence_keys")
    columns = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    params = (*data.values(), encode(keys))
    conn.execute(
        f"INSERT OR IGNORE INTO memory_observations ({columns}, evidence_keys_json) "
        f"VALUES ({marks}, ?)", params,
    )
    conn.execute(
        "INSERT OR IGNORE INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
        (observation.memory_id, encode({
            **data, "observation_kind": data["kind"], "kind": "memory",
            "evidence_keys": keys,
        })),
    )


class AgentMemory:
    def __init__(self, db: Database, settings: SemvecSettings, encoder):
        self.db = db
        self.settings = settings
        self.encoder = encoder
        self._partitions = {}

    def _index(self, scope, observations):
        ids = tuple(o.memory_id for o in observations)
        cached = self._partitions.get(scope)
        if cached and cached[0] == ids:
            return cached[1]
        settings = self.settings
        state = SemvecState(
            config=SemvecConfig(
                dimension=settings.embed_dimension,
                short_term_size=settings.short_term_size,
                medium_term_size=settings.medium_term_size,
                long_term_size=settings.long_term_size,
            ),
            license_key=settings.license_key.get_secret_value(),
        )
        if observations:
            vectors = self.encoder.encode([o.summary for o in observations])
            for vector, observation in zip(vectors, observations, strict=True):
                state.update(np.asarray(vector, dtype=np.float32), observation.summary,
                             meta={"memory_id": observation.memory_id}, dedup_threshold=1.1)
        self._partitions[scope] = ids, state
        return state

    def recall(self, query, role, session_id, cell_id, revision_id, *, limit=4, evidence_exists,
               exclude_job_id=None) -> MemoryRecall:
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT m.* FROM memory_observations m
                   JOIN evidence_outbox o ON m.memory_id=o.projection_key
                   WHERE m.cell_id=? AND m.role=? AND o.delivered=1
                     AND m.index_state!='superseded'
                     AND (m.scope='cell' OR (m.session_id=? AND m.revision_id=?))
                     AND m.source_event_seq NOT IN (SELECT seq FROM events WHERE job_id=?)
                   ORDER BY m.source_event_seq, m.memory_id""",
                (cell_id, role, session_id, revision_id, exclude_job_id),
            ).fetchall()
        features = {}
        for row in rows:
            data = dict(row)
            del data["index_state"]
            data["evidence_keys"] = json.loads(data.pop("evidence_keys_json"))
            memory = MemoryObservation.model_validate(data)
            if memory.kind not in ("holdout", "rejected") and evidence_exists(memory):
                features[memory.memory_id] = memory
        if not features:
            return MemoryRecall()
        query_vector = np.asarray(self.encoder.encode([query])[0], dtype=np.float32)
        length = np.linalg.norm(query_vector)
        if not length:
            return MemoryRecall(eligible=tuple(features.values()))
        scores = {}
        for scope in ("session", "cell"):
            selected = [o for o in features.values() if o.scope == scope]
            state = self._index((scope, session_id if scope == "session" else cell_id, role), selected)
            for item in state.get_all_memories_flat():
                key = (item.meta or {}).get("memory_id")
                if key not in features:
                    continue
                denominator = np.linalg.norm(item.embedding) * length
                if denominator:
                    scores[key] = float(np.dot(item.embedding, query_vector) / denominator)
        selected = tuple(features[key] for key in sorted(scores, key=scores.get, reverse=True)[:limit])
        return MemoryRecall(selected, tuple(features.values()))


def live_recall(db: Database, settings: SemvecSettings, bolt_uri: str):
    """Load embeddings only after a graph-backed observation is available."""
    import asyncio

    encoder_adapter = None

    def retrieve(job, role, query, context):
        nonlocal encoder_adapter
        cell_id = context["cell_version"]
        revision_id = job.source_revision or "unversioned"
        with db.connect() as conn:
            ready = conn.execute(
                """SELECT 1 FROM memory_observations m JOIN evidence_outbox o
                   ON m.memory_id=o.projection_key
                   WHERE m.cell_id=? AND m.role=? AND o.delivered=1
                   AND m.index_state!='superseded'
                   AND (m.scope='cell' OR (m.session_id=? AND m.revision_id=?))
                   AND m.source_event_seq NOT IN (SELECT seq FROM events WHERE job_id=?) LIMIT 1""",
                (cell_id, role, job.session_id, revision_id, job.id),
            ).fetchone()
        if not ready:
            return MemoryRecall()
        from neo4j import GraphDatabase

        with GraphDatabase.driver(bolt_uri, auth=None, connection_timeout=2) as driver:
            with driver.session() as graph:
                def exists(item):
                    result = graph.run(
                        """MATCH (memory:AgentMemory {key:$id})-[:GROUNDED_IN]->(source)
                           RETURN collect(DISTINCT source.key) AS keys""", id=item.memory_id,
                    ).single()
                    return bool(result and set(result["keys"]) == set(item.evidence_keys))

                if encoder_adapter is None:
                    from sentence_transformers import SentenceTransformer

                    encoder = SentenceTransformer(settings.embed_model, device=settings.embed_device,
                                                  local_files_only=True)
                    encoder_adapter = AgentMemory(db, settings, encoder)
                return encoder_adapter.recall(
                    query, role, job.session_id, cell_id, revision_id,
                    evidence_exists=exists, exclude_job_id=job.id,
                )

    async def recall(job, role, query, context):
        if "cell_version" not in context:
            return MemoryRecall()
        try:
            return await asyncio.to_thread(retrieve, job, role, query, context)
        except Exception:
            return MemoryRecall()

    return recall


def remember_event(conn, session, seq, *, role, kind, subject_id, summary, revision=None):
    """Project a verified source event and the observation referencing it."""
    context = json.loads(session["context_json"])
    if not context.get("cell_version"):
        return
    session_id = session["id"]
    revision_id = revision or session["active_revision"] or "unversioned"
    source_key = f"event:{session_id}:{seq}"
    record(conn, MemoryObservation(
        memory_id=f"memory:{session_id}:{seq}:{kind}", source_event_seq=seq,
        session_id=session_id, cell_id=context["cell_version"], role=role, kind=kind,
        subject_id=subject_id, revision_id=revision_id, summary=summary.strip()[:1000],
        evidence_keys=(source_key,),
    ))
    conn.execute(
        "INSERT OR IGNORE INTO evidence_outbox(projection_key,payload_json) VALUES(?,?)",
        (source_key, encode({
            "kind": "source_event", "session_id": session_id, "seq": seq,
            "revision_id": revision_id, "cell_id": context["cell_version"],
        })),
    )
