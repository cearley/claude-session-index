-- Migration 15, from A1 (compressed-raw-archive, D2): one row per archived source file. No foreign key to
-- sessions: a hook can archive a session before any pass has indexed it.

CREATE TABLE IF NOT EXISTS archive_files (
    source_path TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    source_env TEXT NOT NULL,
    is_transcript INTEGER NOT NULL,
    archive_path TEXT NOT NULL UNIQUE,
    archive_ino INTEGER NOT NULL,
    source_size INTEGER NOT NULL,
    source_mtime_ns INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    members INTEGER NOT NULL,
    tail_offset INTEGER NOT NULL,
    tail_sha256 TEXT NOT NULL,
    compressed_size INTEGER NOT NULL,
    archived_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_archive_session ON archive_files(source_env, session_id);
