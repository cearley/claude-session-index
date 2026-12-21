-- session_index/subagent_index.py's queries (A2 D2, D4): the session_subagents rows a parse reads and writes.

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
