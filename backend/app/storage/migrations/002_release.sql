CREATE TABLE IF NOT EXISTS releases (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    candidate_revision TEXT NOT NULL,
    geometry_revision TEXT NOT NULL,
    batch_artifact_id TEXT NOT NULL REFERENCES artifacts(id),
    replay_artifact_id TEXT NOT NULL REFERENCES artifacts(id),
    program_artifact_id TEXT NOT NULL REFERENCES artifacts(id),
    digest TEXT NOT NULL,
    decision TEXT,
    comment TEXT,
    UNIQUE (session_id, candidate_revision)
);
