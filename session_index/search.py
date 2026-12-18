#!/usr/bin/env python3
"""
Session search — importable module.

SessionSearch runs the SQL/FTS5 queries against the session index database;
cli.py is the only CLI built on top of it (the standalone `session-search`
entry point now points at cli.main too -- see pyproject.toml).
"""

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from . import config
except ImportError:
    import config


# A session's last activity: the column every period filter (--week, --month,
# --days) tests, so a long or resumed session counts in any window it was
# active in, not only the one it started in.
LAST_ACTIVE = "COALESCE(s.end_time, s.start_time)"

# Project reports group by project identity (DOMAIN.md, Project), not the
# legacy per-folder project_name, so folders that resolve to one project_id
# land in one bucket. Rows from before project_id fall back to project_name.
# The label is the project's name; without a projects row, the id's last path
# segment (not the full path, which would put home paths in exports); without
# an id, project_name. Queries using PROJECT_LABEL need PROJECT_JOIN.
PROJECT_KEY = "COALESCE(s.project_id, s.project_name)"
_ID_LAST_SEGMENT = "NULLIF(replace(s.project_id, rtrim(s.project_id, replace(s.project_id, '/', '')), ''), '')"
PROJECT_LABEL = f"COALESCE(p.name, {_ID_LAST_SEGMENT}, s.project_name)"
PROJECT_JOIN = "LEFT JOIN projects p ON p.project_id = s.project_id"

# `--project <text>`: a substring of the legacy project_name, the raw folder,
# or the project's name (so a label copied from a report works). The columns
# are COALESCEd to '' and EXISTS is 0 or 1, so the condition is never NULL
# and `NOT` of it is safe (`NULL OR FALSE` would be NULL, dropping the row).
PROJECT_MATCH = (
    "(COALESCE(s.project_name, '') LIKE ? OR COALESCE(s.project, '') LIKE ? OR EXISTS "
    "(SELECT 1 FROM projects pm WHERE pm.project_id = s.project_id AND pm.name LIKE ?))"
)


def project_match_params(text: str) -> list[str]:
    """PROJECT_MATCH's params for `--project <text>`."""
    return [f"%{text}%"] * 3


def _env_dir(path: str) -> str:
    """An environment's config dir from a `source_env` (its `projects` dir)
    or a user-given path: `~` expanded, trailing `/` and `/projects` dropped."""
    p = os.path.expanduser(path).rstrip("/")
    return p[: -len("/projects")] if p.endswith("/projects") else p


def env_name(source_env: str) -> str:
    """The name shown as `env:<name>`: `~/.claude-work/projects` -> `work`,
    `~/.claude/projects` -> `claude`, any other dir -> its last segment."""
    name = _env_dir(source_env).split("/")[-1]
    if name.startswith(".claude-"):
        return name[len(".claude-") :]
    return "claude" if name == ".claude" else name


def env_matches(source_env: str, env: str) -> bool:
    """`--env` rule: a value containing `/` names one directory exactly;
    anything else must equal the env name."""
    if "/" in env:
        return _env_dir(source_env) == _env_dir(env)
    return env_name(source_env) == env


def env_dirs(conn) -> list[str]:
    """Sorted `source_env` values (projects dirs) that have indexed sessions."""
    rows = conn.execute("SELECT DISTINCT source_env FROM sessions WHERE source_env IS NOT NULL").fetchall()
    return sorted(r[0] for r in rows)


def env_names(conn) -> list[str]:
    """Sorted names of the environments that have indexed sessions."""
    return sorted({env_name(d) for d in env_dirs(conn)})


def env_condition(conn, env: str) -> tuple[str, list]:
    """SQL condition (and params) keeping sessions from the environment(s) `env`
    names. `env` is already resolved (see cli._resolve_env): a name, or an
    absolute config-dir path; this does no validation."""
    matched = [d for d in env_dirs(conn) if env_matches(d, env)]
    if not matched:
        return "0", []
    return f"s.source_env IN ({', '.join('?' * len(matched))})", matched


def period_cutoff(days: int) -> str:
    """The UTC cutoff for "the last `days` days", comparable with the stored
    UTC (`Z`-suffixed) timestamps."""
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _window_days(week: bool, days: int | None) -> int | None:
    """`--days N` wins, else `--week` means 7, else no window."""
    return days or (7 if week else None)


class AmbiguousSessionId(LookupError):
    """A session-ID prefix matched more than one session."""

    def __init__(self, prefix: str, matches: list[str]):
        self.prefix = prefix
        self.matches = matches
        shown = ", ".join(matches[:5]) + (", ..." if len(matches) > 5 else "")
        super().__init__(f"Ambiguous session ID '{prefix}' matches {len(matches)} sessions: {shown}")


def _like_contains(text: str) -> str:
    """A LIKE pattern matching `text` as a literal substring: `%`, `_` and the
    escape character itself are escaped. Pair it with `ESCAPE '\\'`."""
    return "%" + _like_literal(text) + "%"


def _like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


FULL_SESSION_ID_LEN = 36  # a UUID; shorter IDs are treated as prefixes


def resolve_session_id(conn: sqlite3.Connection, sid: str) -> str | None:
    """Resolve a possibly-partial session_id (shorter than a UUID's 36 chars)
    to the one indexed session whose ID starts with it, `%`/`_` literal. An
    exact match wins over longer IDs it prefixes. A full-length id is returned
    unchanged, with no existence check. Raises AmbiguousSessionId when the
    prefix matches more than one session."""
    if len(sid) >= FULL_SESSION_ID_LEN:
        return sid
    rows = conn.execute(
        "SELECT session_id FROM sessions WHERE session_id LIKE ? ESCAPE '\\' ORDER BY session_id",
        (_like_literal(sid) + "%",),
    ).fetchall()
    matches = [r[0] for r in rows]
    if sid in matches:
        return sid
    if len(matches) > 1:
        raise AmbiguousSessionId(sid, matches)
    return matches[0] if matches else None


def _escape_fts_query(query: str) -> str:
    """Escape a user query for FTS5 MATCH safety.

    Wraps each token in double quotes so periods, hyphens, and
    reserved words (AND, OR, NOT, NEAR) are treated as literals.
    If the user already quoted a phrase, leave it intact.
    """
    if not query or not query.strip():
        return ""

    tokens = []
    i = 0
    chars = query.strip()

    while i < len(chars):
        # Skip whitespace
        if chars[i].isspace():
            i += 1
            continue

        # Already-quoted phrase — preserve it verbatim
        if chars[i] == '"':
            end = chars.find('"', i + 1)
            if end == -1:
                # Unterminated quote — wrap the rest as a single token
                tokens.append(f'"{chars[i + 1 :]}"')
                break
            tokens.append(chars[i : end + 1])
            i = end + 1
        else:
            # Unquoted token — collect until next whitespace or quote
            start = i
            while i < len(chars) and not chars[i].isspace() and chars[i] != '"':
                i += 1
            token = chars[start:i]
            tokens.append(f'"{token}"')

    return " ".join(tokens)


# `sessions cost` (N4) grouping columns. "day" is the session's local
# start-date: session_models has no per-message timestamps, so a session
# crossing midnight attributes all its tokens to the day it started (unlike
# session_activity's exact per-day split -- see DOMAIN.md, Model usage).
# "project" groups by PROJECT_KEY and is labelled through _GROUP_LABELS.
_COST_GROUPS = {
    "project": PROJECT_KEY,
    "model": "sm.model",
    "env": "s.source_env",
    "day": "date(s.start_time, 'localtime')",
}

# `sessions friction` (N8) grouping columns. A session with several skills
# counts once under each; a session with none has no skill bucket.
_FRICTION_GROUPS = {
    "project": PROJECT_KEY,
    "skill": "sk.skill_name",
}

# Display label for a grouping column whose key isn't itself readable.
_GROUP_LABELS = {"project": PROJECT_LABEL}

_USAGE_SUMS = """
    SUM(sm.input_tokens) AS input_tokens,
    SUM(sm.output_tokens) AS output_tokens,
    SUM(sm.cache_creation_input_tokens) AS cache_creation_input_tokens,
    SUM(sm.cache_read_input_tokens) AS cache_read_input_tokens,
    SUM(sm.input_tokens + sm.output_tokens + sm.cache_creation_input_tokens
        + sm.cache_read_input_tokens) AS total_tokens
"""


def _model_rates(model: str, price_table: dict) -> dict | None:
    """Rates for a model: exact or longest-prefix key in the price table."""
    matches = [k for k in price_table if model.startswith(k)]
    return price_table[max(matches, key=len)] if matches else None


def _estimate_cost(row, rates: dict) -> float:
    """USD for one row of token sums, with rates in USD per million tokens."""
    return (
        row["input_tokens"] * rates.get("input", 0)
        + row["output_tokens"] * rates.get("output", 0)
        + row["cache_creation_input_tokens"] * rates.get("cache_write", 0)
        + row["cache_read_input_tokens"] * rates.get("cache_read", 0)
    ) / 1_000_000


def _role_filter(mine: bool, claude: bool) -> str | None:
    """The one role `search` narrows to, or None when neither or both of
    --mine/--claude are given."""
    if mine == claude:
        return None
    return "user" if mine else "assistant"


class SessionSearch:
    def __init__(self, db_path: Path = None):
        self.db_path = db_path or config.get_db_path()
        self.conn = None

    def connect(self):
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        # Apply source_env migration if needed (safe on existing DBs)
        existing_cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sessions)")]
        if "source_env" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN source_env TEXT")
            self.conn.commit()

    def close(self):
        if self.conn:
            self.conn.close()

    def search(
        self, query: str, limit: int = 20, mine: bool = False, claude: bool = False, include_automated: bool = False
    ) -> list[dict]:
        """Full-text search across session content.

        By default searches every role (user/assistant/summary -- N1, fixes G1).
        `mine` restricts to the user's own text, `claude` to Claude's replies; both
        can't narrow at once, so if both are set the restriction is dropped (same
        as neither). One result per session: the best-ranked matching role wins,
        and `matched_in` says which role that was. Automated sessions are left
        out unless `include_automated`.
        """
        role_filter = _role_filter(mine, claude)

        sql = """
            SELECT session_id, role,
                   snippet(session_content, 2, '>>>', '<<<', '...', 40) as snippet
            FROM session_content
            WHERE session_content MATCH ?
        """
        fts_query = _escape_fts_query(query)
        if not fts_query:
            return []
        params = [fts_query]
        if role_filter:
            sql += " AND role = ?"
            params.append(role_filter)
        if not include_automated:
            sql += " AND session_id IN (SELECT session_id FROM sessions s WHERE COALESCE(s.is_automated, 0) = 0)"
        sql += " ORDER BY rank LIMIT ?"
        # Overfetch: several roles of the same session can match: only the first
        # (best-ranked) is kept, so the candidate pool must be wider than `limit`.
        params.append(limit * 4)

        matches = []
        seen = set()
        for row in self.conn.execute(sql, params).fetchall():
            if row["session_id"] in seen:
                continue
            seen.add(row["session_id"])
            matches.append(row)
            if len(matches) >= limit:
                break

        results = []
        for match in matches:
            srow = self.conn.execute(
                """
                SELECT session_id, project_name, title, title_display,
                       client, tags, exchange_count, start_time,
                       duration_minutes, has_compaction, source_env
                FROM sessions WHERE session_id = ?
                """,
                (match["session_id"],),
            ).fetchone()
            if not srow:
                continue
            r = dict(srow)
            r["snippet"] = match["snippet"]
            r["matched_in"] = match["role"]
            r["topics"] = self._get_topics(r["session_id"])
            results.append(r)
        return results

    def find(
        self,
        client: str = None,
        tag: str = None,
        tool: str = None,
        agent: str = None,
        skill: str = None,
        file: str = None,
        date: str = None,
        week: bool = False,
        days: int = None,
        project: str = None,
        project_id: str = None,
        exclude_project: str = None,
        has_compaction: bool = None,
        env: str = None,
        branch: str = None,
        include_automated: bool = False,
        limit: int = 20,
    ) -> list[dict]:
        """Filter sessions by various criteria."""
        conditions = []
        params = []

        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")

        if client:
            conditions.append("s.client LIKE ?")
            params.append(f"%{client}%")

        if tag:
            conditions.append("s.tags LIKE ?")
            params.append(f"%{tag}%")

        if tool:
            conditions.append("s.session_id IN (SELECT session_id FROM session_tools WHERE tool_name LIKE ?)")
            params.append(f"%{tool}%")

        if agent:
            conditions.append("s.session_id IN (SELECT session_id FROM session_agents WHERE agent_name LIKE ?)")
            params.append(f"%{agent}%")

        if skill:
            conditions.append("s.session_id IN (SELECT session_id FROM session_skills WHERE skill_name LIKE ?)")
            params.append(f"%{skill}%")

        if file:
            conditions.append(
                "s.session_id IN (SELECT session_id FROM session_files"
                " WHERE path LIKE ? ESCAPE '\\' OR rel_path LIKE ? ESCAPE '\\')"
            )
            params.extend([_like_contains(file), _like_contains(file)])

        if project:
            conditions.append(PROJECT_MATCH)
            params.extend(project_match_params(project))

        if project_id:
            conditions.append("s.project_id = ?")
            params.append(project_id)

        if date:
            conditions.append("s.start_time LIKE ?")
            params.append(f"{date}%")

        window = _window_days(week, days)
        if window:
            conditions.append(f"{LAST_ACTIVE} >= ?")
            params.append(period_cutoff(window))

        if exclude_project:
            conditions.append(f"NOT {PROJECT_MATCH}")
            params.extend(project_match_params(exclude_project))

        if has_compaction is not None:
            conditions.append("s.has_compaction = ?")
            params.append(1 if has_compaction else 0)

        if env:
            env_sql, env_params = env_condition(self.conn, env)
            conditions.append(env_sql)
            params.extend(env_params)

        if branch:
            conditions.append("s.git_branch LIKE ?")
            params.append(f"%{branch}%")

        where = " AND ".join(conditions) if conditions else "1=1"
        params.append(limit)

        rows = self.conn.execute(
            f"""
            SELECT s.session_id, s.project_name, s.title, s.title_display,
                   s.client, s.tags, s.exchange_count, s.start_time,
                   s.duration_minutes, s.has_compaction, s.source_env,
                   s.cwd, s.git_branch, s.cc_version, s.entrypoint,
                   s.file_path, s.active_minutes, s.project_id
            FROM sessions s
            WHERE {where}
            ORDER BY s.start_time DESC
            LIMIT ?
        """,
            params,
        ).fetchall()

        results = []
        for row in rows:
            r = dict(row)
            r["topics"] = self._get_topics(row["session_id"])
            results.append(r)
        return results

    def resolve_session_prefix(self, sid: str) -> str | None:
        """See `resolve_session_id`: prefix lookup used by every command that
        takes a session ID. Raises AmbiguousSessionId on several matches."""
        return resolve_session_id(self.conn, sid)

    def session_header(self, session_id: str) -> dict | None:
        """title_display/start_time/project_name for one session's header
        banner (e.g. `sessions topics`'s box-drawing header)."""
        row = self.conn.execute(
            "SELECT title_display, start_time, project_name FROM sessions WHERE session_id=?", (session_id,)
        ).fetchone()
        return dict(row) if row else None

    def topics(self, session_id: str) -> list[dict]:
        """Get topic timeline for a session."""
        rows = self.conn.execute(
            """
            SELECT topic, captured_at, exchange_number, source
            FROM session_topics
            WHERE session_id = ?
            ORDER BY captured_at
        """,
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def recent(self, n: int = 10, env: str = None, include_automated: bool = False) -> list[dict]:
        """Get N most recent sessions."""
        return self.find(limit=n, env=env, include_automated=include_automated)

    def stats(self) -> dict:
        """Get overall statistics."""
        try:
            from session_index.indexer import SessionIndexer
        except ImportError:
            try:
                from .indexer import SessionIndexer
            except ImportError:
                try:
                    from session_indexer import SessionIndexer
                except ImportError:
                    return {"error": "SessionIndexer not available"}
        indexer = SessionIndexer(self.db_path)
        indexer.conn = self.conn
        return indexer.get_stats()

    def tools_usage(self, tool_name: str = None, limit: int = 20) -> list[dict]:
        """Find sessions using a specific tool, or show top tools."""
        if tool_name:
            rows = self.conn.execute(
                """
                SELECT s.session_id, s.title, s.title_display, s.start_time,
                       st.tool_name, st.use_count
                FROM session_tools st
                JOIN sessions s ON s.session_id = st.session_id
                WHERE st.tool_name LIKE ?
                ORDER BY st.use_count DESC
                LIMIT ?
            """,
                (f"%{tool_name}%", limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT tool_name, SUM(use_count) as total,
                       COUNT(DISTINCT session_id) as session_count
                FROM session_tools
                GROUP BY tool_name
                ORDER BY total DESC
                LIMIT ?
            """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def skills_usage(self, skill_name: str = None, limit: int = 20) -> list[dict]:
        """Find sessions using a specific skill/slash command, or show top skills."""
        if skill_name:
            rows = self.conn.execute(
                """
                SELECT s.session_id, s.title, s.title_display, s.start_time,
                       sk.skill_name, sk.source, sk.use_count
                FROM session_skills sk
                JOIN sessions s ON s.session_id = sk.session_id
                WHERE sk.skill_name LIKE ?
                ORDER BY sk.use_count DESC
                LIMIT ?
            """,
                (f"%{skill_name}%", limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT skill_name, source, SUM(use_count) as total,
                       COUNT(DISTINCT session_id) as session_count
                FROM session_skills
                GROUP BY skill_name, source
                ORDER BY total DESC
                LIMIT ?
            """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def files_usage(
        self, path_substring: str = None, session_id: str = None, limit: int = 20, include_automated: bool = False
    ) -> list[dict]:
        """Sessions that touched a given file, newest first, or everything
        touched in one session (N2, fixes G2, serves UC2). The path search
        leaves automated sessions out unless `include_automated`; naming one
        session lists its files whatever its flag."""
        if session_id:
            rows = self.conn.execute(
                """
                SELECT session_id, path, rel_path, op, count, first_ts, last_ts
                FROM session_files
                WHERE session_id = ?
                ORDER BY last_ts DESC
                """,
                (session_id,),
            ).fetchall()
            return [dict(r) for r in rows]

        like = _like_contains(path_substring) if path_substring else "%"
        rows = self.conn.execute(
            """
            SELECT s.session_id, s.title, s.title_display, s.start_time,
                   sf.path, sf.rel_path, sf.op, sf.count, sf.last_ts
            FROM session_files sf
            JOIN sessions s ON s.session_id = sf.session_id
            WHERE (sf.path LIKE ? ESCAPE '\\' OR sf.rel_path LIKE ? ESCAPE '\\')
              AND (? OR COALESCE(s.is_automated, 0) = 0)
            ORDER BY s.start_time DESC
            LIMIT ?
        """,
            (like, like, 1 if include_automated else 0, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def activity(
        self,
        by: str = "day",
        start: str = None,
        end: str = None,
        project: str = None,
        project_id: str = None,
        client: str = None,
        include_automated: bool = False,
        limit: int = 200,
    ) -> list[dict]:
        """Active minutes grouped by local day and/or project (N5, serves
        UC3 -- "what have I been working on"). Each row carries session_ids
        as evidence: the sessions that make up that bucket's total, traceable
        back via `sessions resume`/`sessions context`."""
        group_cols = [c for c in by.split(",") if c in ("day", "project")] or ["day"]
        col_sql = {"day": "sa.local_date", "project": PROJECT_KEY}
        label_sql = {"day": "sa.local_date", "project": PROJECT_LABEL}
        select_cols = ", ".join(f"{label_sql[c]} AS {c}" for c in group_cols)
        group_by = ", ".join(col_sql[c] for c in group_cols)
        order_by = ", ".join(f"{c} DESC" for c in group_cols)

        conditions = []
        params = []
        if start:
            conditions.append("sa.local_date >= ?")
            params.append(start)
        if end:
            conditions.append("sa.local_date <= ?")
            params.append(end)
        if project:
            conditions.append(PROJECT_MATCH)
            params.extend(project_match_params(project))
        if project_id:
            conditions.append("s.project_id = ?")
            params.append(project_id)
        if client:
            conditions.append("s.client LIKE ?")
            params.append(f"%{client}%")
        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")
        where = " AND ".join(conditions) if conditions else "1=1"

        rows = self.conn.execute(
            f"""
            SELECT {select_cols},
                   SUM(sa.active_minutes) AS active_minutes,
                   COUNT(DISTINCT sa.session_id) AS session_count,
                   GROUP_CONCAT(DISTINCT s.client) AS clients,
                   GROUP_CONCAT(DISTINCT {PROJECT_LABEL}) AS projects,
                   GROUP_CONCAT(DISTINCT sa.session_id) AS session_ids,
                   GROUP_CONCAT(DISTINCT s.title_display) AS titles
            FROM session_activity sa
            JOIN sessions s ON s.session_id = sa.session_id
            {PROJECT_JOIN}
            WHERE {where}
            GROUP BY {group_by}
            ORDER BY {order_by}
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def cost(
        self,
        by: str = "model",
        since: str = None,
        include_automated: bool = False,
        price_table: dict = None,
        limit: int = 200,
    ) -> list[dict]:
        """Token usage from session_models grouped by project, model, env or
        day (N4). Each row carries the four usage sums, session_count and
        cache_hit_rate (cache_read / (cache_read + input), None when both are
        0). With a non-empty price_table, rows also get estimated_cost (None
        if none of the bucket's models is priced) and unpriced_models; without
        one, those keys are absent. `since` filters on the session's last
        activity (LAST_ACTIVE)."""
        group = by if by in _COST_GROUPS else "model"
        col = _COST_GROUPS[group]
        label = _GROUP_LABELS.get(group, col)

        conditions = []
        params = []
        if since:
            conditions.append(f"{LAST_ACTIVE} >= ?")
            params.append(since)
        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")
        where = " AND ".join(conditions) if conditions else "1=1"
        order = "day DESC" if group == "day" else "total_tokens DESC"

        rows = self.conn.execute(
            f"""
            SELECT {label} AS {group}, {col} AS _key, {_USAGE_SUMS},
                   SUM(sm.messages) AS messages,
                   COUNT(DISTINCT sm.session_id) AS session_count
            FROM session_models sm
            JOIN sessions s ON s.session_id = sm.session_id
            {PROJECT_JOIN}
            WHERE {where}
            GROUP BY {col}
            ORDER BY {order}
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()

        results = [dict(r) for r in rows]
        if price_table:
            self._add_estimated_cost(results, group, where, params, price_table)
        for d in results:
            del d["_key"]
            denom = d["cache_read_input_tokens"] + d["input_tokens"]
            d["cache_hit_rate"] = d["cache_read_input_tokens"] / denom if denom else None
        return results

    def _add_estimated_cost(self, rows: list[dict], group: str, where: str, params: list, price_table: dict) -> None:
        """Price each (bucket, model) pair separately -- rates are per model,
        and a project/env/day bucket can mix models. A row is matched on its
        `_key` (the grouping key) when it has one, else on its `group` value."""
        col = _COST_GROUPS[group]
        per_model = self.conn.execute(
            f"""
            SELECT {col} AS bucket, sm.model AS model, {_USAGE_SUMS}
            FROM session_models sm
            JOIN sessions s ON s.session_id = sm.session_id
            WHERE {where}
            GROUP BY {col}, sm.model
            """,
            params,
        ).fetchall()

        costs: dict = {}
        unpriced: dict = {}
        for r in per_model:
            rates = _model_rates(r["model"], price_table)
            if rates is not None:
                costs[r["bucket"]] = costs.get(r["bucket"], 0.0) + _estimate_cost(r, rates)
            elif r["total_tokens"]:
                unpriced.setdefault(r["bucket"], []).append(r["model"])
        for row in rows:
            key = row.get("_key", row[group])
            row["estimated_cost"] = costs.get(key)
            row["unpriced_models"] = sorted(unpriced.get(key, []))

    def friction(
        self,
        by: str = "project",
        since: str = None,
        include_automated: bool = False,
        limit: int = 200,
    ) -> list[dict]:
        """Per project or skill (N8, AC-N8-1): how many sessions had at
        least one interrupt, tool error, AskUserQuestion call and correction
        (`interrupted`, `tool_errored`, `asked_user`, `corrected`), out of
        `session_count`. Skill buckets join through session_skills, so each
        session is counted once per skill it used. Rows not re-parsed since
        N8 (counts still NULL) are left out. `since` filters on the session's
        last activity (LAST_ACTIVE)."""
        group = by if by in _FRICTION_GROUPS else "project"
        col = _FRICTION_GROUPS[group]
        label = _GROUP_LABELS.get(group, col)
        join = (
            "JOIN (SELECT DISTINCT session_id, skill_name FROM session_skills) sk ON sk.session_id = s.session_id"
            if group == "skill"
            else ""
        )

        conditions = ["s.interrupts IS NOT NULL"]
        params = []
        if since:
            conditions.append(f"{LAST_ACTIVE} >= ?")
            params.append(since)
        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")
        where = " AND ".join(conditions)

        rows = self.conn.execute(
            f"""
            SELECT {label} AS {group},
                   COUNT(*) AS session_count,
                   SUM(s.interrupts > 0) AS interrupted,
                   SUM(s.tool_errors > 0) AS tool_errored,
                   SUM(s.ask_user_questions > 0) AS asked_user,
                   SUM(s.corrections > 0) AS corrected
            FROM sessions s
            {PROJECT_JOIN}
            {join}
            WHERE {where}
            GROUP BY {col}
            ORDER BY session_count DESC, {group}
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def first_tool_audit(
        self,
        match: str,
        within: int = 10,
        before_edit: bool = False,
        project: str = None,
        project_id: str = None,
        include_automated: bool = False,
        limit: int = 50,
    ) -> list[dict]:
        """Sessions where no tool name matching `match` (substring) appears
        among their first `within` `kind='tool'` events (N7, AC-N7-1).
        `before_edit` narrows that window further to tool calls before the
        session's first file-editing call, and only considers sessions that
        edited something. Sessions with no tool events at all (including
        rows not yet re-parsed since N7) are never listed."""
        conditions = ["s.session_id IN (SELECT session_id FROM tool_rows)"]
        params: list = [within, _like_contains(match), 1 if before_edit else 0]
        if before_edit:
            conditions.append("s.session_id IN (SELECT session_id FROM first_edit)")
        if project:
            conditions.append(PROJECT_MATCH)
            params.extend(project_match_params(project))
        if project_id:
            conditions.append("s.project_id = ?")
            params.append(project_id)
        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")
        where = " AND ".join(conditions)

        rows = self.conn.execute(
            f"""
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
                  AND t.name LIKE ? ESCAPE '\\'
                  AND (? = 0 OR t.seq < fe.edit_seq)
            )
              AND {where}
            ORDER BY s.start_time DESC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def memory_report(
        self,
        since: str = None,
        within: int = 10,
        include_automated: bool = False,
        match: str = "basic-memory",
    ) -> list[dict]:
        """Per-session memory-workflow overhead (N9, AC-N9-1): `tool_calls`
        (`kind='tool'` events), `memory_calls` (those whose name contains
        `match`) and `memory_first_k` (memory calls among the first `within`
        tool calls). One row per session with tool events, most memory calls
        first. `since` filters on the session's last activity (end_time,
        else start_time)."""
        conditions = []
        params: list = [_like_contains(match), _like_contains(match), within]
        if since:
            conditions.append(f"{LAST_ACTIVE} >= ?")
            params.append(since)
        if not include_automated:
            conditions.append("COALESCE(s.is_automated, 0) = 0")
        where = " AND ".join(conditions) if conditions else "1=1"

        rows = self.conn.execute(
            f"""
            WITH tool_rows AS (
                SELECT session_id, name,
                       ROW_NUMBER() OVER (PARTITION BY session_id ORDER BY seq) AS rn
                FROM session_events
                WHERE kind = 'tool'
            )
            SELECT s.session_id, s.title, s.title_display, s.start_time, s.project_name,
                   COUNT(*) AS tool_calls,
                   SUM(t.name LIKE ? ESCAPE '\\') AS memory_calls,
                   SUM(t.name LIKE ? ESCAPE '\\' AND t.rn <= ?) AS memory_first_k
            FROM tool_rows t
            JOIN sessions s ON s.session_id = t.session_id
            WHERE {where}
            GROUP BY s.session_id
            ORDER BY memory_calls DESC, s.start_time DESC
            """,
            params,
        ).fetchall()
        return [dict(r) for r in rows]

    def latest_compaction_summary(self, session_id: str) -> str | None:
        """The most recent compaction-summary topic for a session, if any
        (N3, serves UC5's "where did we leave off"). Summaries from one parse
        share captured_at; they're inserted in transcript order, so the
        highest id among them is the last one."""
        row = self.conn.execute(
            """
            SELECT topic FROM session_topics
            WHERE session_id = ? AND source = 'compaction_summary'
            ORDER BY captured_at DESC, id DESC
            LIMIT 1
            """,
            (session_id,),
        ).fetchone()
        return row["topic"] if row else None

    def _get_topics(self, session_id: str) -> list[dict]:
        """Get topics for a session (compact)."""
        rows = self.conn.execute(
            """
            SELECT topic, source
            FROM session_topics
            WHERE session_id = ?
            ORDER BY captured_at
            LIMIT 10
        """,
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]
