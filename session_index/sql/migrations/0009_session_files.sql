-- Migration 9, from dc5df61 (N2): files touched per session.

CREATE TABLE IF NOT EXISTS session_files (
    session_id TEXT NOT NULL,
    path TEXT NOT NULL,
    rel_path TEXT,
    op TEXT NOT NULL,
    count INTEGER DEFAULT 0,
    first_ts TEXT,
    last_ts TEXT,
    PRIMARY KEY (session_id, path, op),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_files_path ON session_files(path);
CREATE INDEX IF NOT EXISTS idx_files_rel_path ON session_files(rel_path);
