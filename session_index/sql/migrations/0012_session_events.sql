-- Migration 12, from 00ca610 (N7): ordered event log.

CREATE TABLE IF NOT EXISTS session_events (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT,
    kind TEXT NOT NULL,
    name TEXT,
    detail TEXT,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_events_kind_name ON session_events(kind, name);
