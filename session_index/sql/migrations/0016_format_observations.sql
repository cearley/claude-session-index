-- Migration 16, from A5 (format-drift-canary, D3): the transcript-format values each parse sees, per Claude Code
-- version, and their reviews. Both accumulate: no re-index, prune or deleted transcript removes a row. No foreign
-- key to sessions, like archive_files.

CREATE TABLE IF NOT EXISTS format_observations (
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    cc_version TEXT,
    first_seen TEXT,
    last_seen TEXT,
    sample_session_id TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_format_observations_key
    ON format_observations(kind, value, ifnull(cc_version, ''));

CREATE TABLE IF NOT EXISTS format_reviews (
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    notified_at TEXT,
    acked_at TEXT,
    PRIMARY KEY (kind, value)
);
