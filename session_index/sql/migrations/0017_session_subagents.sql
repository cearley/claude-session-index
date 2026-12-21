-- Migration 17, from A2 (subagent-transcripts, D1, D6): one row per indexed subagent transcript (a child) of an
-- indexed session. agent_key is `<session_id>/<agent_id>`, the owner key the child's facts are stored under in the
-- per-session tables. A snapshot per row, re-parsed with its session; rows are never deleted. No foreign key.

CREATE TABLE IF NOT EXISTS session_subagents (
    agent_key TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    parent_agent_id TEXT,
    agent_type TEXT,
    team_name TEXT,
    description TEXT,
    prompt TEXT,
    start_time TEXT,
    end_time TEXT,
    active_minutes INTEGER,
    interrupts INTEGER,
    tool_errors INTEGER,
    ask_user_questions INTEGER,
    ended TEXT NOT NULL,
    model TEXT,
    cc_version TEXT,
    file_path TEXT NOT NULL,
    file_size INTEGER,
    mtime_ns INTEGER,
    file_hash TEXT,
    parser_version INTEGER,
    indexed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_subagents_session ON session_subagents(session_id);
