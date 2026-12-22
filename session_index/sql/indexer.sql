-- Fixed queries of the indexer (session_index/indexer.py), loaded as
-- session_index.sql.IndexerSQL. config.py and topic_capture.py share a few.

-- name: stored_project_id
SELECT project_id FROM sessions WHERE session_id=?

-- name: session_env_and_path
SELECT source_env, file_path FROM sessions WHERE session_id=?

-- name: project_exists
SELECT project_id FROM projects WHERE project_id=?

-- name: update_project
UPDATE projects SET name=?, last_seen=? WHERE project_id=?

-- name: insert_project
INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES (?, ?, ?, ?)

-- name: upsert_session
-- Every column is rewritten on re-parse (session-indexing spec).
INSERT INTO sessions (
    session_id, project, project_name, title, title_display, tags,
    client, machine, file_path, source_env, file_size, exchange_count,
    message_count,
    start_time, end_time, duration_minutes, model, has_compaction,
    compaction_count, active_minutes, active_days,
    project_id, cwd, git_branch, cc_version, entrypoint, is_automated,
    interrupts, tool_errors, ask_user_questions, corrections,
    parser_version, indexed_at, last_modified, file_hash
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
          ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(session_id) DO UPDATE SET
    project=excluded.project, project_name=excluded.project_name,
    file_path=excluded.file_path, start_time=excluded.start_time,
    title=excluded.title, title_display=excluded.title_display,
    tags=excluded.tags, client=excluded.client,
    machine=excluded.machine,
    source_env=excluded.source_env,
    file_size=excluded.file_size, exchange_count=excluded.exchange_count,
    message_count=excluded.message_count,
    end_time=excluded.end_time, duration_minutes=excluded.duration_minutes,
    model=excluded.model, has_compaction=excluded.has_compaction,
    compaction_count=excluded.compaction_count,
    active_minutes=excluded.active_minutes, active_days=excluded.active_days,
    project_id=excluded.project_id, cwd=excluded.cwd,
    git_branch=excluded.git_branch, cc_version=excluded.cc_version,
    entrypoint=excluded.entrypoint,
    is_automated=excluded.is_automated,
    interrupts=excluded.interrupts, tool_errors=excluded.tool_errors,
    ask_user_questions=excluded.ask_user_questions, corrections=excluded.corrections,
    parser_version=excluded.parser_version,
    indexed_at=excluded.indexed_at, last_modified=excluded.last_modified,
    file_hash=excluded.file_hash

-- name: delete_tools
DELETE FROM session_tools WHERE session_id=?

-- name: insert_tool
INSERT INTO session_tools (session_id, tool_name, use_count) VALUES (?, ?, ?)

-- name: delete_agents
DELETE FROM session_agents WHERE session_id=?

-- name: insert_agent
INSERT INTO session_agents (session_id, agent_name, invocation_count) VALUES (?, ?, ?)

-- name: delete_skills
DELETE FROM session_skills WHERE session_id=?

-- name: insert_skill
INSERT INTO session_skills (session_id, skill_name, source, use_count) VALUES (?, ?, ?, ?)

-- name: delete_models
DELETE FROM session_models WHERE session_id=?

-- name: insert_model
INSERT INTO session_models (
    session_id, model, messages, input_tokens, output_tokens,
    cache_creation_input_tokens, cache_read_input_tokens
) VALUES (?, ?, ?, ?, ?, ?, ?)

-- name: find_topic
SELECT id FROM session_topics WHERE session_id=? AND topic=? AND source=?

-- name: insert_topic
INSERT INTO session_topics (session_id, topic, captured_at, exchange_number, source) VALUES (?, ?, ?, ?, ?)

-- name: delete_content
DELETE FROM session_content WHERE session_id=?

-- name: insert_content
INSERT INTO session_content (session_id, role, content) VALUES (?, ?, ?)

-- name: delete_files
DELETE FROM session_files WHERE session_id=?

-- name: insert_file
INSERT INTO session_files (
    session_id, path, rel_path, op, count, first_ts, last_ts
) VALUES (?, ?, ?, ?, ?, ?, ?)

-- name: delete_activity
DELETE FROM session_activity WHERE session_id=?

-- name: insert_activity
INSERT INTO session_activity (session_id, local_date, active_minutes) VALUES (?, ?, ?)

-- name: delete_events
DELETE FROM session_events WHERE session_id=?

-- name: insert_event
INSERT INTO session_events (session_id, seq, ts, kind, name, detail) VALUES (?, ?, ?, ?, ?, ?)

-- name: delete_turns
DELETE FROM session_turns WHERE session_id=?

-- name: insert_turn
INSERT INTO session_turns (session_id, turn, ts, model, input_tokens, cache_read_tokens, cache_creation_tokens,
    output_tokens) VALUES (?, ?, ?, ?, ?, ?, ?, ?)

-- name: delete_footprint
DELETE FROM session_footprint WHERE session_id=?

-- name: insert_piece
INSERT INTO session_footprint (session_id, seq, turn, kind, name, size) VALUES (?, ?, ?, ?, ?, ?)

-- name: delete_hooks
DELETE FROM session_hooks WHERE session_id=?

-- name: insert_hook
INSERT INTO session_hooks (session_id, seq, ts, hook_event, hook_name, tool_use_id, outcome, command, exit_code,
    duration_ms, message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

-- name: delete_guardrails
DELETE FROM session_guardrails WHERE session_id=?

-- name: insert_guardrail
INSERT INTO session_guardrails (session_id, seq, event_seq, ts, kind, hook_name, command, tool, source, followed_by,
    message) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

-- name: backfill_existing
SELECT file_hash, file_path, source_env, parser_version FROM sessions WHERE session_id=?

-- name: set_source_env
UPDATE sessions SET source_env=? WHERE session_id=?

-- name: incremental_existing
SELECT file_hash, file_path, parser_version FROM sessions WHERE session_id=?

-- name: has_sessions_table
-- First-run check (config.ensure_indexed).
SELECT name FROM sqlite_master WHERE type='table' AND name='sessions'

-- name: count_sessions
SELECT COUNT(*) FROM sessions

-- name: count_topics
SELECT COUNT(*) FROM session_topics

-- name: count_tools
-- Sessions' own rows only: a child's rows carry its child key (A2 D7), as in the next two.
SELECT COUNT(DISTINCT tool_name) FROM session_tools WHERE session_id IN (SELECT session_id FROM sessions)

-- name: count_agents
SELECT COUNT(DISTINCT agent_name) FROM session_agents WHERE session_id IN (SELECT session_id FROM sessions)

-- name: sessions_by_project
SELECT project_name, COUNT(*) as cnt FROM sessions GROUP BY project_name ORDER BY cnt DESC

-- name: sessions_by_client
SELECT client, COUNT(*) as cnt FROM sessions WHERE client IS NOT NULL GROUP BY client ORDER BY cnt DESC

-- name: top_tools
SELECT tool_name, SUM(use_count) as total FROM session_tools WHERE session_id IN (SELECT session_id FROM sessions)
GROUP BY tool_name ORDER BY total DESC LIMIT 10

-- name: sessions_with_topics
SELECT COUNT(DISTINCT session_id) FROM session_topics

-- name: date_range
SELECT MIN(start_time) as earliest, MAX(start_time) as latest FROM sessions WHERE start_time IS NOT NULL
