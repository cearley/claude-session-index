-- Migration 19, from A4 (setup-postmortems, D1): a transcript's hook runs, and its guardrail hits (tool calls and turn
-- ends a hook blocked, and calls a permission check denied). event_seq is the hit's row in session_events, NULL for a
-- Stop hook's block. Both are snapshot tables under one owner key, a session id or a subagent's child key (A2 D1),
-- replaced on every parse. Doesn't defer on a held lock (schema.STEPS): a pass without the tables would stamp its
-- sessions 19 with no hooks.

CREATE TABLE IF NOT EXISTS session_hooks (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT,
    hook_event TEXT NOT NULL,
    hook_name TEXT NOT NULL,
    tool_use_id TEXT,
    outcome TEXT NOT NULL,
    command TEXT,
    exit_code INTEGER,
    duration_ms INTEGER,
    message TEXT,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_guardrails (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_seq INTEGER,
    ts TEXT,
    kind TEXT NOT NULL,
    hook_name TEXT,
    command TEXT,
    tool TEXT,
    source TEXT,
    followed_by TEXT,
    message TEXT,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_hooks_name ON session_hooks(hook_name);
