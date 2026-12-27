-- Fixed queries of session search and listing (session_index/search.py), loaded
-- as session_index.sql.SearchSQL.
--
-- Dynamic queries carry {slots}: session_index.sql.Template fills them only
-- from the whitelist maps in search.py, and values stay ? parameters.

-- name: env_dirs
SELECT DISTINCT source_env FROM sessions WHERE source_env IS NOT NULL

-- name: session_ids_with_prefix
-- Prefix lookup; the caller escapes % and _ in the prefix.
SELECT session_id FROM sessions WHERE session_id LIKE ? ESCAPE '\' ORDER BY session_id

-- name: search_result_session
SELECT session_id, project_name, title, title_display,
       client, tags, exchange_count, start_time,
       duration_minutes, has_compaction, source_env
FROM sessions WHERE session_id = ?

-- name: session_header
SELECT title_display, start_time, project_name FROM sessions WHERE session_id=?

-- name: topic_timeline
SELECT topic, captured_at, exchange_number, source
FROM session_topics
WHERE session_id = ?
ORDER BY captured_at

-- name: sessions_using_tool
-- {owner} (here and below) is the table, or with --agents (A2 D7) its rows summed per owner: a child's rows count
-- as its session's (search_filters.py OWNER_FILLS).
SELECT s.session_id, s.title, s.title_display, s.start_time,
       st.tool_name, st.use_count
FROM {owner} st
JOIN sessions s ON s.session_id = st.session_id
WHERE st.tool_name LIKE ?
ORDER BY st.use_count DESC
LIMIT ?

-- name: top_tools
SELECT tool_name, SUM(use_count) as total,
       COUNT(DISTINCT session_id) as session_count
FROM {owner}
-- Sessions' own rows only (A2 D7): a child's rows carry its child key.
WHERE session_id IN (SELECT session_id FROM sessions)
GROUP BY tool_name
ORDER BY total DESC
LIMIT ?

-- name: sessions_using_skill
SELECT s.session_id, s.title, s.title_display, s.start_time,
       sk.skill_name, sk.source, sk.use_count
FROM {owner} sk
JOIN sessions s ON s.session_id = sk.session_id
WHERE sk.skill_name LIKE ?
ORDER BY sk.use_count DESC
LIMIT ?

-- name: top_skills
SELECT skill_name, source, SUM(use_count) as total,
       COUNT(DISTINCT session_id) as session_count
FROM {owner}
WHERE session_id IN (SELECT session_id FROM sessions)
GROUP BY skill_name, source
ORDER BY total DESC
LIMIT ?

-- name: files_in_session
SELECT session_id, path, rel_path, op, count, first_ts, last_ts
FROM {owner}
WHERE session_id = ? AND session_id IN (SELECT session_id FROM sessions)
ORDER BY last_ts DESC

-- name: sessions_touching_path
-- Either path form matches; the caller escapes % and _. The ? before OR is include_automated.
SELECT s.session_id, s.title, s.title_display, s.start_time,
       sf.path, sf.rel_path, sf.op, sf.count, sf.last_ts
FROM {owner} sf
JOIN sessions s ON s.session_id = sf.session_id
WHERE (sf.path LIKE ? ESCAPE '\' OR sf.rel_path LIKE ? ESCAPE '\')
  AND (? OR COALESCE(s.is_automated, 0) = 0)
ORDER BY s.start_time DESC
LIMIT ?

-- name: latest_compaction_summary
SELECT topic FROM session_topics
WHERE session_id = ? AND source = 'compaction_summary'
ORDER BY captured_at DESC, id DESC
LIMIT 1

-- name: topics_compact
SELECT topic, source
FROM session_topics
WHERE session_id = ?
ORDER BY captured_at
LIMIT 10

-- name: search_content
-- Full-text matches, one per session: each content row's owner is its session, or for a child key (A2 D8) the
-- session in session_subagents. Params: the query; the role to keep, twice (NULL for every role); sessions' own
-- rows only (--mine: a child's prompts aren't the user's); include_automated; the limit. The best-ranked row of
-- each owner is kept in SQL, so a session with many children can't crowd out the rest; snippets come after
-- (search_snippets), for the kept rows only. agent_* are set when the kept row is a child's. {children} is
-- session_subagents, or an empty stand-in on a DB short of schema step 17 (read paths never migrate).
WITH hits AS (
    SELECT rowid AS content_rowid, session_id AS matched_id, role, rank AS score
    FROM session_content
    WHERE session_content MATCH ? AND (? IS NULL OR role = ?)
), owned AS (
    SELECT h.content_rowid, h.matched_id, h.role, h.score, COALESCE(c.session_id, h.matched_id) AS owner_id,
           c.agent_id, c.agent_type, c.description AS agent_description
    FROM hits h LEFT JOIN {children} c ON c.agent_key = h.matched_id
), ranked AS (
    SELECT o.*, ROW_NUMBER() OVER (PARTITION BY o.owner_id ORDER BY o.score, o.content_rowid) AS n
    FROM owned o JOIN sessions s ON s.session_id = o.owner_id
    WHERE (? = 0 OR o.agent_id IS NULL) AND (? OR COALESCE(s.is_automated, 0) = 0)
)
SELECT content_rowid, owner_id, role, agent_id, agent_type, agent_description
FROM ranked
WHERE n = 1
ORDER BY score, content_rowid
LIMIT ?

-- name: search_snippets
-- The snippets of search_content's kept rows (a JSON list of rowids): the same MATCH, so the marks are the query's.
SELECT rowid AS content_rowid, snippet(session_content, 2, '>>>', '<<<', '...', 40) AS snippet
FROM session_content
WHERE session_content MATCH ? AND rowid IN (SELECT value FROM json_each(?))

-- name: find_sessions
SELECT s.session_id, s.project_name, s.title, s.title_display,
       s.client, s.tags, s.exchange_count, s.start_time,
       s.duration_minutes, s.has_compaction, s.source_env,
       s.cwd, s.git_branch, s.cc_version, s.entrypoint,
       s.file_path, s.active_minutes, s.project_id
FROM sessions s
WHERE {where}
ORDER BY s.start_time DESC
LIMIT ?

-- name: activity
-- date_range adds the local-date bounds that are set, as plain comparisons so
-- they stay a range search on idx_activity_date.
SELECT {select_cols},
       SUM(sa.active_minutes) AS active_minutes,
       COUNT(DISTINCT sa.session_id) AS session_count,
       GROUP_CONCAT(DISTINCT s.client) AS clients,
       GROUP_CONCAT(DISTINCT {project_label}) AS projects,
       GROUP_CONCAT(DISTINCT sa.session_id) AS session_ids,
       GROUP_CONCAT(DISTINCT s.title_display) AS titles
FROM session_activity sa
JOIN sessions s ON s.session_id = sa.session_id
{project_join}
WHERE {where}{date_range}
GROUP BY {group_by}
ORDER BY {order_by}
LIMIT ?

-- name: cost
SELECT {select_col} AS label, {col} AS group_key, {usage_sums},
       SUM(sm.messages) AS messages,
       COUNT(DISTINCT sm.session_id) AS session_count
FROM {owner} sm
JOIN sessions s ON s.session_id = sm.session_id
{project_join}
WHERE {where}
GROUP BY {col}
ORDER BY {order_by}
LIMIT ?

-- name: cost_per_model
-- Token sums per (bucket, model) pair, for pricing: rates are per model.
-- {owner} as in cost, so the prices cover the same rows as the tokens.
SELECT {col} AS bucket, sm.model AS model, {usage_sums}
FROM {owner} sm
JOIN sessions s ON s.session_id = sm.session_id
WHERE {where}
GROUP BY {col}, sm.model

-- name: friction
-- Rows not re-parsed since N8 (counts still NULL) are left out. {signals} counts the session's own signals, or with
-- --agents (A2 D7) the session's or any child's.
SELECT {select_col} AS label,
       COUNT(*) AS session_count,
       {signals},
       SUM(s.corrections > 0) AS corrected
FROM sessions s
{project_join}
{skill_join}
WHERE s.interrupts IS NOT NULL AND {where}
GROUP BY {col}
ORDER BY {order_by}
LIMIT ?

-- name: first_tool_audit
-- ? order: within, the LIKE pattern, before_edit (twice), the filters' params, limit.
WITH tool_rows AS (
    SELECT session_id, seq, name,
           ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY seq) AS rn
    FROM session_events
    WHERE kind = 'tool'
),
first_edit AS (
    SELECT session_id, MIN(seq) AS edit_seq
    FROM session_events
    WHERE kind = 'tool' AND name IN ('Edit', 'Write', 'MultiEdit', 'NotebookEdit')
    GROUP BY session_id
)
SELECT s.session_id, s.title, s.title_display, s.start_time, s.project_name
FROM sessions s
WHERE NOT EXISTS (
    SELECT 1 FROM tool_rows t
    LEFT JOIN first_edit fe ON fe.session_id = t.session_id
    WHERE t.session_id = s.session_id
      AND t.rn <= ?
      AND t.name LIKE ? ESCAPE '\'
      AND (? = 0 OR t.seq < fe.edit_seq)
)
  AND s.session_id IN (SELECT session_id FROM tool_rows)
  AND (? = 0 OR s.session_id IN (SELECT session_id FROM first_edit))
  AND {where}
ORDER BY s.start_time DESC
LIMIT ?

-- name: memory_report
-- ? order: the LIKE pattern (twice), within, the filters' params.
WITH tool_rows AS (
    SELECT session_id, name,
           ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY seq) AS rn
    FROM session_events
    WHERE kind = 'tool'
)
SELECT s.session_id, s.title, s.title_display, s.start_time, s.project_name,
       COUNT(*) AS tool_calls,
       SUM(t.name LIKE ? ESCAPE '\') AS memory_calls,
       SUM(t.name LIKE ? ESCAPE '\' AND t.rn <= ?) AS memory_first_k
FROM tool_rows t
JOIN sessions s ON s.session_id = t.session_id
WHERE {where}
GROUP BY s.session_id
ORDER BY memory_calls DESC, s.start_time DESC
