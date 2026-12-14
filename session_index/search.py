#!/usr/bin/env python3
"""
Session search — CLI + importable module.

Search and query the session index database.

Usage:
    python3 -m session_index.search search "query"
    python3 -m session_index.search find --client "Connection Lab" --tag "hook"
    python3 -m session_index.search topics <session_id>
    python3 -m session_index.search recent [N]
    python3 -m session_index.search stats
    python3 -m session_index.search tools <tool_name>
"""

import sqlite3
import sys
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


def _env_label(source_env: str) -> str:
    """Derive env:<name> label from a source_env path.

    /Users/craig/.claude-personal/projects → env:personal
    /Users/craig/.claude-work/projects     → env:work
    /Users/craig/.claude/projects          → env:claude
    Custom paths (e.g. /custom/sessions)  → env:sessions (last segment, no stripping)
    """
    p = source_env.rstrip("/")
    if p.endswith("/projects"):
        p = p[: -len("/projects")]
    name = p.split("/")[-1]
    if name.startswith(".claude-"):
        name = name[len(".claude-") :]
    elif name == ".claude":
        name = "claude"
    return f"env:{name}"


def _format_snippet_line(r: dict) -> str | None:
    """The quoted snippet line, tagged with which role matched when it isn't the
    user's own text (N1, fixes G1)."""
    if not r.get("snippet"):
        return None
    snippet = r["snippet"].replace(">>>", "").replace("<<<", "").replace("\n", " ")[:120]
    matched_in = r.get("matched_in")
    tag = f" ({matched_in})" if matched_in and matched_in != "user" else ""
    return f'    "{snippet}"{tag}'


def format_result(r: dict, show_topics: bool = True) -> str:
    """Format a single search result for CLI output."""
    lines = []

    # Title line with bullet
    sid = r["session_id"][:8]
    title = r.get("title_display") or r.get("title") or "(unnamed)"
    if len(title) > 70:
        title = title[:67] + "..."
    lines.append(f"  ◆ {sid} · {title}")

    # Metadata line
    meta = []
    if r.get("start_time"):
        meta.append(r["start_time"][:10])
    if r.get("source_env"):
        meta.append(_env_label(r["source_env"]))
    if r.get("project_name"):
        meta.append(r["project_name"])
    if r.get("client"):
        meta.append(r["client"])
    if r.get("exchange_count"):
        meta.append(f"{r['exchange_count']} exchanges")
    if r.get("duration_minutes"):
        meta.append(f"{r['duration_minutes']}min")
    if r.get("has_compaction"):
        meta.append("compacted")
    if meta:
        lines.append(f"    {' · '.join(meta)}")

    # Snippet (from FTS search)
    snippet_line = _format_snippet_line(r)
    if snippet_line:
        lines.append(snippet_line)

    # Topics
    if show_topics and r.get("topics"):
        topic_strs = [t["topic"] for t in r["topics"][:5]]
        if topic_strs:
            lines.append(f"    topics: {' → '.join(topic_strs)}")

    # Tags
    if r.get("tags"):
        lines.append(f"    [{r['tags']}]")

    # Resume command — visually distinct as an action
    lines.append(f"    → claude --resume {r['session_id']}")

    return "\n".join(lines)


def _resume_command(r: dict) -> str:
    """The exact command to resume a session (N3, serves UC5): `cd <cwd> &&
    [CLAUDE_CONFIG_DIR=<env dir>] claude --resume <id>`. CLAUDE_CONFIG_DIR is
    left out for the default ~/.claude environment -- recognized by name, not
    by comparing against this machine's actual home directory, since the
    session being resumed may not be this machine's."""
    cwd = r.get("cwd") or "?"
    prefix = ""
    source_env = r.get("source_env")
    if source_env:
        env_dir = source_env.rstrip("/")
        if env_dir.endswith("/projects"):
            env_dir = env_dir[: -len("/projects")]
        if not env_dir.endswith("/.claude"):
            prefix = f"CLAUDE_CONFIG_DIR={env_dir} "
    return f"cd {cwd} && {prefix}claude --resume {r['session_id']}"


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Session search")
    parser.add_argument("--db-path", type=str, default=None, help="Path to sessions.db (overrides config)")
    subparsers = parser.add_subparsers(dest="command")

    # search
    sp = subparsers.add_parser("search", help="Full-text search")
    sp.add_argument("query", help="Search query")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.add_argument("--context", action="store_true", help="Show conversation exchanges inline with results")

    # find
    sp = subparsers.add_parser("find", help="Filter sessions")
    sp.add_argument("--client", help="Filter by client name")
    sp.add_argument("--tag", help="Filter by tag")
    sp.add_argument("--tool", help="Filter by tool used")
    sp.add_argument("--agent", help="Filter by agent used")
    sp.add_argument("--date", help="Filter by date (YYYY-MM-DD)")
    sp.add_argument("--week", action="store_true", help="Last 7 days")
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--compacted", action="store_true", help="Only compacted sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)

    # topics
    sp = subparsers.add_parser("topics", help="Topic timeline for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")

    # recent
    sp = subparsers.add_parser("recent", help="Recent sessions")
    sp.add_argument("n", nargs="?", type=int, default=10)

    # stats
    subparsers.add_parser("stats", help="Database statistics")

    # tools
    sp = subparsers.add_parser("tools", help="Tool usage")
    sp.add_argument("tool_name", nargs="?", help="Specific tool to search for")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    db_path = Path(args.db_path) if args.db_path else config.get_db_path()
    config.ensure_indexed(db_path)
    searcher = SessionSearch(db_path=db_path)
    searcher.connect()

    try:
        if args.command == "search":
            results = searcher.search(args.query, args.limit)
            if not results:
                print(f"No results for: {args.query}")
                return
            print(f'\n🔍 {len(results)} results for "{args.query}"\n')
            for r in results:
                print(format_result(r))
                if args.context:
                    try:
                        from session_index.analyzer import get_context
                    except ImportError:
                        try:
                            from .analyzer import get_context
                        except ImportError:
                            try:
                                from session_analyzer import get_context
                            except ImportError:
                                print("    (context not available — analyzer module not found)")
                                print()
                                continue
                    ctx = get_context(r["session_id"], query=args.query, limit=3)
                    if ctx.get("exchanges"):
                        for ex in ctx["exchanges"]:
                            ts = ex["timestamp"][:16] if ex["timestamp"] else ""
                            try:
                                dt = datetime.fromisoformat(ts)
                                ts_display = dt.strftime("%b %d, %H:%M")
                            except (ValueError, TypeError):
                                ts_display = ts
                            print(f"    ┌─ {ts_display} {'─' * max(1, 36 - len(ts_display))}")
                            user_preview = ex["user"][:250].replace("\n", " ")
                            asst_preview = ex["assistant"][:250].replace("\n", " ")
                            print(f"    │ 🧑 {user_preview}")
                            print(f"    │ 🤖 {asst_preview}")
                            print(f"    └{'─' * 42}")
                print()

        elif args.command == "find":
            results = searcher.find(
                client=args.client,
                tag=args.tag,
                tool=args.tool,
                agent=args.agent,
                date=args.date,
                week=args.week,
                project=args.project,
                has_compaction=True if args.compacted else None,
                limit=args.limit,
            )
            if not results:
                print("No sessions match those filters.")
                return
            print(f"\n📋 {len(results)} sessions\n")
            for r in results:
                print(format_result(r))
                print()

        elif args.command == "topics":
            # Support partial session ID
            sid = args.session_id
            if len(sid) < 36:
                row = searcher.conn.execute(
                    "SELECT session_id FROM sessions WHERE session_id LIKE ?", (f"{sid}%",)
                ).fetchone()
                if row:
                    sid = row["session_id"]
                else:
                    print(f"No session found matching: {sid}")
                    return

            topics = searcher.topics(sid)
            if not topics:
                print(f"No topics recorded for session {sid[:8]}")
                return

            # Get session info
            session = searcher.conn.execute(
                "SELECT title_display, start_time, project_name FROM sessions WHERE session_id=?", (sid,)
            ).fetchone()

            if session:
                title = session["title_display"] or "(unnamed)"
                print(f"\n╭─── {title} {'─' * max(1, 44 - len(title))}")
                meta = []
                if session["start_time"]:
                    meta.append(session["start_time"][:16])
                if session["project_name"]:
                    meta.append(session["project_name"])
                print(f"│ {' · '.join(meta)}")
                print(f"╰{'─' * 48}")

            print(f"\n💬 Topic timeline ({len(topics)} entries)\n")
            for t in topics:
                ts = t["captured_at"][:16] if t["captured_at"] else ""
                ex = f" (exchange {t['exchange_number']})" if t["exchange_number"] else ""
                src = t["source"]
                print(f"  [{src:20s}] {ts}{ex}")
                print(f"                       {t['topic']}")
                print()

        elif args.command == "recent":
            results = searcher.recent(args.n)
            print(f"\n📋 Last {len(results)} sessions\n")
            for r in results:
                print(format_result(r))
                print()

        elif args.command == "stats":
            stats = searcher.stats()
            print("\n📊 Database overview")
            print(f"{'═' * 40}")
            print(f"  Sessions:  {stats.get('total_sessions', 0)}")
            print(f"  Topics:    {stats.get('total_topics', 0)}")
            print(f"  Tools:     {stats.get('total_tools', 0)} distinct")
            print(f"  Agents:    {stats.get('total_agents', 0)} distinct")
            dr = stats.get("date_range", {})
            if dr.get("earliest"):
                print(f"  Range:     {dr['earliest']} → {dr['latest']}")
            if stats.get("by_project"):
                print("\n  📁 By project")
                print(f"  {'─' * 36}")
                for name, cnt in list(stats["by_project"].items())[:10]:
                    print(f"  {name:25s}  {cnt:>5d}")
            if stats.get("top_tools"):
                print("\n  🔧 Top tools")
                print(f"  {'─' * 36}")
                for name, cnt in list(stats["top_tools"].items())[:10]:
                    print(f"  {name:25s}  {cnt:>5d}")
            print()

        elif args.command == "tools":
            results = searcher.tools_usage(args.tool_name)
            if args.tool_name:
                print(f"\n🔧 Sessions using '{args.tool_name}'\n")
                for r in results:
                    sid = r["session_id"][:8]
                    title = r.get("title_display") or r.get("title") or "(unnamed)"
                    print(f"  ◆ {sid} · {r['tool_name']} ×{r['use_count']}  {title}")
            else:
                print("\n🔧 Top tools across all sessions\n")
                for r in results:
                    print(f"  {r['tool_name']:25s}  {r['total']:>6d} uses  ({r['session_count']} sessions)")

    finally:
        searcher.close()


if __name__ == "__main__":
    main()
