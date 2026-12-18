-- Migration 3, from 263fc03 (F2, F3): skill use and real compaction count.

CREATE TABLE IF NOT EXISTS session_skills (
    session_id TEXT NOT NULL,
    skill_name TEXT NOT NULL,
    source TEXT NOT NULL,
    use_count INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, skill_name, source),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

ALTER TABLE sessions ADD COLUMN compaction_count INTEGER DEFAULT 0;
