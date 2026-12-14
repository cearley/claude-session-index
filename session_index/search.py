#!/usr/bin/env python3
"""
Session search — importable module.

SessionSearch runs the SQL/FTS5 queries against the session index database;
cli.py is the only CLI built on top of it (the standalone `session-search`
entry point now points at cli.main too -- see pyproject.toml).
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

try:
    from . import config
except ImportError:
    import config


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

    def search(self, query: str, limit: int = 20, mine: bool = False, claude: bool = False) -> list[dict]:
        """Full-text search across session content.

        By default searches every role (user/assistant/summary -- N1, fixes G1).
        `mine` restricts to the user's own text, `claude` to Claude's replies; both
        can't narrow at once, so if both are set the restriction is dropped (same
        as neither). One result per session: the best-ranked matching role wins,
        and `matched_in` says which role that was.
        """
        role_filter = None
        if mine and not claude:
            role_filter = "user"
        elif claude and not mine:
            role_filter = "assistant"

        sql = """
            SELECT session_id, role,
                   snippet(session_content, 2, '>>>', '<<<', '...', 40) as snippet
            FROM session_content
            WHERE session_content MATCH ?
        """
        params = [_escape_fts_query(query)]
        if role_filter:
            sql += " AND role = ?"
            params.append(role_filter)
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
                "s.session_id IN (SELECT session_id FROM session_files WHERE path LIKE ? OR rel_path LIKE ?)"
            )
            params.extend([f"%{file}%", f"%{file}%"])

        if project:
            conditions.append("(s.project_name LIKE ? OR s.project LIKE ?)")
            params.extend([f"%{project}%", f"%{project}%"])

        if project_id:
            conditions.append("s.project_id = ?")
            params.append(project_id)

        if date:
            conditions.append("s.start_time LIKE ?")
            params.append(f"{date}%")

        if week:
            week_ago = (datetime.now() - timedelta(days=7)).isoformat()
            conditions.append("s.start_time >= ?")
            params.append(week_ago)

        if days:
            days_ago = (datetime.now() - timedelta(days=days)).isoformat()
            conditions.append("s.start_time >= ?")
            params.append(days_ago)

        if exclude_project:
            conditions.append("NOT (s.project_name LIKE ? OR s.project LIKE ?)")
            params.extend([f"%{exclude_project}%", f"%{exclude_project}%"])

        if has_compaction is not None:
            conditions.append("s.has_compaction = ?")
            params.append(1 if has_compaction else 0)

        if env:
            conditions.append("s.source_env LIKE ?")
            params.append(f"%{env}%")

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
        """Resolve a possibly-partial session_id (shorter than a UUID's 36
        chars) to its full form via a LIKE prefix match. A full-length id is
        returned unchanged, with no existence check -- matches the lookup
        `sessions topics`/`sessions context` have always done."""
        if len(sid) >= 36:
            return sid
        row = self.conn.execute("SELECT session_id FROM sessions WHERE session_id LIKE ?", (f"{sid}%",)).fetchone()
        return row["session_id"] if row else None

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

    def files_usage(self, path_substring: str = None, session_id: str = None, limit: int = 20) -> list[dict]:
        """Sessions that touched a given file, newest first, or everything
        touched in one session (N2, fixes G2, serves UC2)."""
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

        like = f"%{path_substring}%" if path_substring else "%"
        rows = self.conn.execute(
            """
            SELECT s.session_id, s.title, s.title_display, s.start_time,
                   sf.path, sf.rel_path, sf.op, sf.count, sf.last_ts
            FROM session_files sf
            JOIN sessions s ON s.session_id = sf.session_id
            WHERE sf.path LIKE ? OR sf.rel_path LIKE ?
            ORDER BY s.start_time DESC
            LIMIT ?
        """,
            (like, like, limit),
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
        col_sql = {"day": "sa.local_date", "project": "s.project_name"}
        select_cols = ", ".join(f"{col_sql[c]} AS {c}" for c in group_cols)
        group_by = ", ".join(col_sql[c] for c in group_cols)

        conditions = []
        params = []
        if start:
            conditions.append("sa.local_date >= ?")
            params.append(start)
        if end:
            conditions.append("sa.local_date <= ?")
            params.append(end)
        if project:
            conditions.append("(s.project_name LIKE ? OR s.project LIKE ?)")
            params.extend([f"%{project}%", f"%{project}%"])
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
                   GROUP_CONCAT(DISTINCT s.project_name) AS projects,
                   GROUP_CONCAT(DISTINCT sa.session_id) AS session_ids,
                   GROUP_CONCAT(DISTINCT s.title_display) AS titles
            FROM session_activity sa
            JOIN sessions s ON s.session_id = sa.session_id
            WHERE {where}
            GROUP BY {group_by}
            ORDER BY {group_by} DESC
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
        params: list = [within, f"%{match}%", 1 if before_edit else 0]
        if before_edit:
            conditions.append("s.session_id IN (SELECT session_id FROM first_edit)")
        if project:
            conditions.append("(s.project_name LIKE ? OR s.project LIKE ?)")
            params.extend([f"%{project}%", f"%{project}%"])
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
                  AND t.name LIKE ?
                  AND (? = 0 OR t.seq < fe.edit_seq)
            )
              AND {where}
            ORDER BY s.start_time DESC
            LIMIT ?
            """,
            [*params, limit],
        ).fetchall()
        return [dict(r) for r in rows]

    def latest_compaction_summary(self, session_id: str) -> str | None:
        """The most recent compaction-summary topic for a session, if any
        (N3, serves UC5's "where did we leave off")."""
        row = self.conn.execute(
            """
            SELECT topic FROM session_topics
            WHERE session_id = ? AND source = 'compaction_summary'
            ORDER BY captured_at DESC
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
