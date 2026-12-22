-- session_index/postmortem.py's queries (A4 D7). Read only: the readers never migrate the DB. A query over a session
-- and its subagents takes the session id twice, and orders by time, then by each transcript's own order.

-- name: session
SELECT session_id, title_display, project_name, source_env, start_time, active_minutes, cc_version, parser_version,
       interrupts, tool_errors, ask_user_questions, corrections
FROM sessions
WHERE session_id = ?

-- name: has_events
-- Any event at all, prompts included.
SELECT 1 FROM session_events WHERE session_id = ? LIMIT 1

-- name: events
-- A user's answer to a question is stored as a failed result; its kind here is 'answer'.
SELECT session_id AS owner, ts,
       CASE WHEN kind = 'error' AND name IN ('AskUserQuestion', 'ExitPlanMode') AND detail LIKE 'The user doesn''t want to proceed%'
            THEN 'answer' ELSE kind END AS kind,
       name
FROM session_events
WHERE (session_id = ? OR session_id IN (SELECT agent_key FROM session_subagents WHERE session_id = ?))
  AND kind IN ('tool', 'skill', 'slash', 'error', 'compact')
ORDER BY ts IS NULL, ts, session_id, seq

-- name: hook_counts
SELECT hook_name, outcome, COUNT(*) AS count
FROM session_hooks
WHERE session_id = ? OR session_id IN (SELECT agent_key FROM session_subagents WHERE session_id = ?)
GROUP BY hook_name, outcome
ORDER BY hook_name, outcome

-- name: hook_problems
SELECT ts, hook_name, outcome, command, message
FROM session_hooks
WHERE (session_id = ? OR session_id IN (SELECT agent_key FROM session_subagents WHERE session_id = ?))
  AND outcome IN ('blocked', 'error', 'cancelled')
ORDER BY ts IS NULL, ts, session_id, seq

-- name: hits
SELECT session_id AS owner, ts, kind, hook_name, command, tool, source, followed_by, message
FROM session_guardrails
WHERE session_id = ? OR session_id IN (SELECT agent_key FROM session_subagents WHERE session_id = ?)
ORDER BY ts IS NULL, ts, session_id, seq

-- name: child_counts
-- Each subagent's own counts; other_failures are its failed results that are no guardrail hit or question's answer.
SELECT c.agent_id,
       (SELECT COUNT(*) FROM session_hooks h
        WHERE h.session_id = c.agent_key AND h.outcome IN ('ran', 'error', 'cancelled')) AS hook_runs,
       (SELECT COUNT(*) FROM session_guardrails g WHERE g.session_id = c.agent_key) AS hits,
       (SELECT COUNT(*) FROM session_events e
        WHERE e.session_id = c.agent_key AND e.kind = 'error' AND e.name IS NOT 'api_error'
          AND NOT (IFNULL(e.name, '') IN ('AskUserQuestion', 'ExitPlanMode')
                   AND IFNULL(e.detail, '') LIKE 'The user doesn''t want to proceed%')) AS other_failures,
       COALESCE(c.interrupts, 0) AS interrupts,
       COALESCE(c.tool_errors, 0) AS tool_errors
FROM session_subagents c
WHERE c.session_id = ?
