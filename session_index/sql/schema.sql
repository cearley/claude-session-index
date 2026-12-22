-- The index's current schema, applied as a whole to a new, empty database
-- (session_index/schema.py records it as the latest migration version).
-- Existing databases reach the same structure through sql/migrations/; any
-- change here needs a matching new migration step.

CREATE TABLE sessions (
    session_id TEXT PRIMARY KEY,
    project TEXT,
    project_name TEXT,
    title TEXT,
    title_display TEXT,
    tags TEXT,
    client TEXT,
    machine TEXT,
    source_env TEXT,
    file_path TEXT NOT NULL,
    file_size INTEGER,
    exchange_count INTEGER DEFAULT 0,
    message_count INTEGER DEFAULT 0,
    start_time TEXT,
    end_time TEXT,
    duration_minutes INTEGER,
    model TEXT,
    has_compaction INTEGER DEFAULT 0,
    compaction_count INTEGER DEFAULT 0,
    active_minutes INTEGER,
    active_days INTEGER,
    project_id TEXT,
    cwd TEXT,
    git_branch TEXT,
    cc_version TEXT,
    entrypoint TEXT,
    is_automated INTEGER DEFAULT 0,
    interrupts INTEGER,
    tool_errors INTEGER,
    ask_user_questions INTEGER,
    corrections INTEGER,
    parser_version INTEGER,
    indexed_at TEXT NOT NULL,
    last_modified TEXT,
    file_hash TEXT
);

CREATE TABLE projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    first_seen TEXT,
    last_seen TEXT
);

CREATE TABLE session_topics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    topic TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    exchange_number INTEGER,
    source TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_tools (
    session_id TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    use_count INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, tool_name),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_agents (
    session_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    invocation_count INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, agent_name),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_skills (
    session_id TEXT NOT NULL,
    skill_name TEXT NOT NULL,
    source TEXT NOT NULL,
    use_count INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, skill_name, source),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_models (
    session_id TEXT NOT NULL,
    model TEXT NOT NULL,
    messages INTEGER DEFAULT 0,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    cache_creation_input_tokens INTEGER DEFAULT 0,
    cache_read_input_tokens INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, model),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_files (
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

CREATE TABLE session_activity (
    session_id TEXT NOT NULL,
    local_date TEXT NOT NULL,
    active_minutes INTEGER DEFAULT 0,
    PRIMARY KEY (session_id, local_date),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_events (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT,
    kind TEXT NOT NULL,
    name TEXT,
    detail TEXT,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE session_turns (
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

CREATE TABLE session_footprint (
    session_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    turn INTEGER NOT NULL,
    kind TEXT NOT NULL,
    name TEXT,
    size INTEGER NOT NULL,
    PRIMARY KEY (session_id, seq),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
);

CREATE TABLE archive_files (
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

CREATE TABLE format_observations (
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    cc_version TEXT,
    first_seen TEXT,
    last_seen TEXT,
    sample_session_id TEXT NOT NULL
);

CREATE UNIQUE INDEX idx_format_observations_key
    ON format_observations(kind, value, ifnull(cc_version, ''));

CREATE TABLE format_reviews (
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    acked_at TEXT,
    PRIMARY KEY (kind, value)
);

CREATE TABLE session_hooks (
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

CREATE TABLE session_guardrails (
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

CREATE TABLE session_subagents (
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

CREATE INDEX idx_subagents_session ON session_subagents(session_id);

CREATE INDEX idx_activity_date ON session_activity(local_date);
CREATE INDEX idx_events_kind_name ON session_events(kind, name);
CREATE INDEX idx_footprint_kind_name ON session_footprint(kind, name);
CREATE INDEX idx_hooks_name ON session_hooks(hook_name);
CREATE INDEX idx_sessions_project ON sessions(project);
CREATE INDEX idx_sessions_client ON sessions(client);
CREATE INDEX idx_sessions_start ON sessions(start_time);
CREATE INDEX idx_topics_session ON session_topics(session_id);
CREATE INDEX idx_topics_source ON session_topics(source);
CREATE INDEX idx_files_path ON session_files(path);
CREATE INDEX idx_files_rel_path ON session_files(rel_path);
CREATE INDEX idx_archive_session ON archive_files(source_env, session_id);

CREATE VIRTUAL TABLE session_content USING fts5(
    session_id UNINDEXED,
    role UNINDEXED,
    content,
    tokenize='porter unicode61'
);
