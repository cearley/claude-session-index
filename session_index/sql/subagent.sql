-- session_index/subagent_index.py's queries (A2 D2, D4): the session_subagents rows a parse reads and writes.

-- name: has_subagent_table
-- Whether the DB has reached schema step 17; the readers (search, `sessions agents`) never migrate it.
SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'session_subagents'

-- name: stored_children
-- The child rows a session already has, for the due check and for keeping an unreadable child's old row.
SELECT agent_id, file_path, file_size, mtime_ns, parser_version
FROM session_subagents WHERE session_id = ?

-- name: upsert_child
INSERT INTO session_subagents (
    agent_key, session_id, agent_id, parent_agent_id, agent_type, team_name, description, prompt,
    start_time, end_time, active_minutes, interrupts, tool_errors, ask_user_questions, ended, model, cc_version,
    file_path, file_size, mtime_ns, file_hash, parser_version, indexed_at
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(agent_key) DO UPDATE SET
    session_id = excluded.session_id,
    agent_id = excluded.agent_id,
    parent_agent_id = excluded.parent_agent_id,
    agent_type = excluded.agent_type,
    team_name = excluded.team_name,
    description = excluded.description,
    prompt = excluded.prompt,
    start_time = excluded.start_time,
    end_time = excluded.end_time,
    active_minutes = excluded.active_minutes,
    interrupts = excluded.interrupts,
    tool_errors = excluded.tool_errors,
    ask_user_questions = excluded.ask_user_questions,
    ended = excluded.ended,
    model = excluded.model,
    cc_version = excluded.cc_version,
    file_path = excluded.file_path,
    file_size = excluded.file_size,
    mtime_ns = excluded.mtime_ns,
    file_hash = excluded.file_hash,
    parser_version = excluded.parser_version,
    indexed_at = excluded.indexed_at

-- name: children_of
-- One session's children for `sessions agents` (A2 D9): tool calls and tokens (input, output, cache write and
-- cache read) from the per-session tables under the child key. Unreadable children (no start time) sort last.
SELECT c.agent_id, c.parent_agent_id, c.agent_type, c.team_name, c.description, c.prompt, c.start_time,
       COALESCE(c.active_minutes, 0) AS active_minutes, c.ended,
       COALESCE((SELECT SUM(t.use_count) FROM session_tools t WHERE t.session_id = c.agent_key), 0) AS tool_calls,
       COALESCE((SELECT SUM(m.input_tokens + m.output_tokens + m.cache_creation_input_tokens
                            + m.cache_read_input_tokens)
                 FROM session_models m WHERE m.session_id = c.agent_key), 0) AS tokens
FROM session_subagents c
WHERE c.session_id = ?
ORDER BY c.start_time IS NULL, c.start_time, c.agent_id

-- name: child_file
-- One child's transcript path, for `--context` under a search hit in it (A2 D8).
SELECT file_path FROM session_subagents WHERE agent_key = ?
