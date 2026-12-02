CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    active_revision TEXT,
    context_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    command_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    operation TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    source_revision TEXT,
    attempt INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'queued',
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0, 1)),
    detail TEXT,
    UNIQUE (session_id, command_id)
);
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(state);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    job_id TEXT REFERENCES jobs(id),
    attempt INTEGER,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_cursor ON events(session_id, seq);
CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    revision TEXT NOT NULL,
    kind TEXT NOT NULL,
    digest TEXT NOT NULL,
    path TEXT NOT NULL,
    UNIQUE (path)
);
CREATE TABLE IF NOT EXISTS reviews (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    revision TEXT NOT NULL,
    source_revision TEXT,
    kind TEXT NOT NULL,
    artifact_ids_json TEXT NOT NULL,
    decision TEXT,
    comment TEXT
);
CREATE TABLE IF NOT EXISTS evidence_outbox (
    projection_key TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0 CHECK(delivered IN (0, 1))
);
CREATE TABLE IF NOT EXISTS memory_observations (
    memory_id TEXT PRIMARY KEY,
    source_event_seq INTEGER NOT NULL REFERENCES events(seq),
    session_id TEXT NOT NULL REFERENCES sessions(id),
    cell_id TEXT NOT NULL,
    role TEXT NOT NULL,
    kind TEXT NOT NULL,
    subject_id TEXT NOT NULL,
    revision_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    summary TEXT NOT NULL,
    evidence_keys_json TEXT NOT NULL,
    index_state TEXT NOT NULL DEFAULT 'pending'
);
