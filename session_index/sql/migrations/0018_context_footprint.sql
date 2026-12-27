-- Migration 18, from A3 (context-footprint, D1): a transcript's turns (one per API call, with its usage) and the
-- pieces the model was sent, each in UTF-8 bytes and the turn it first went into. Both are snapshot tables under one
-- owner key, a session id or a subagent's child key (A2 D1), replaced on every parse. Doesn't defer on a held lock
-- (schema.STEPS): a pass without the tables would stamp its sessions 18 with no footprints.

CREATE TABLE IF NOT EXISTS session_turns (
    session_id TEXT NOT NULL,
    turn INTEGER NOT NULL,
    ts TEXT,
    model TEXT,
    input_tokens INTEGER NOT NULL,
    cache_read_tokens INTEGER NOT NULL,
    cache_creation_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    PRIMARY KEY (session_id, turn),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS session_footprint (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT,
    size INTEGER NOT NULL,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_footprint_kind_name ON session_footprint(kind, name);
