-- Migration 11, from 681faf1 (N5): active time by day.

CREATE TABLE IF NOT EXISTS session_activity (
    session_id TEXT NOT NULL,
    local_date TEXT NOT NULL,
    active_minutes INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, local_date),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_activity_date ON session_activity(local_date);
