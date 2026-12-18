-- Migration 5, from c99d955 (F5): Project entity plus cwd/branch/version/entrypoint.

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    first_seen TEXT,
    last_seen TEXT
);

ALTER TABLE sessions ADD COLUMN project_id TEXT;
ALTER TABLE sessions ADD COLUMN cwd TEXT;
ALTER TABLE sessions ADD COLUMN git_branch TEXT;
ALTER TABLE sessions ADD COLUMN cc_version TEXT;
ALTER TABLE sessions ADD COLUMN entrypoint TEXT;
