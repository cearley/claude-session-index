#!/usr/bin/env python3
"""
Unified CLI for claude-session-index.

Plain text defaults to search — no subcommands needed for the common case.

Usage:
    sessions "webhook debugging"                # search (default; searches your text, Claude's replies, and summaries)
    sessions "webhook" --context                # search with conversation excerpts
    sessions "webhook" --claude                 # only search Claude's replies
    sessions "webhook" --mine                   # only search your own messages
    sessions context a5b111c6 "failure"         # conversation around matches
    sessions context a5b111c6                   # all exchanges
    sessions analytics --week                   # this week's stats
    sessions analytics --client "Acme"          # per-client stats
    sessions recent                             # last 10 sessions
    sessions recent 20                          # last 20 sessions
    sessions resume --project .                 # where did we leave off (current folder)
    sessions resume --project . --branch oauth  # ...on a specific branch
    sessions recent --include-automated         # include scratch/SDK/near-empty sessions
    sessions activity --week                    # active time per day, this week
    sessions activity --by project --format freshbooks   # FreshBooks-ready CSV
    sessions find --tool Task --week            # filter sessions
    sessions find --file setup-memory-workflow  # sessions that touched a path
    sessions files setup-memory-workflow        # sessions that touched a path, with op counts
    sessions files --session a5b111c6           # files touched in one session
    sessions tools                              # top tools across sessions
    sessions tools "Bash"                       # sessions using specific tool
    sessions topics <session_id>                # topic timeline
    sessions stats                              # database overview
    sessions index                              # re-index new/modified
    sessions index --backfill                   # re-index everything

Cross-session synthesis ("what have I tried before?") isn't a CLI command --
ask Claude directly; the session-index skill searches, reads matching sessions,
and synthesizes in-session via a subagent. See skills/session-index/SKILL.md.
"""

import csv
import sys
from datetime import datetime, timedelta
from pathlib import Path

try:
    from . import config
    from .analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
        last_messages,
    )
    from .search import SessionSearch, _env_label, _resume_command, format_result
except ImportError:
    import config
    from analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
        last_messages,
    )
    from search import SessionSearch, _env_label, _resume_command, format_result


SUBCOMMANDS = {
    "context",
    "analytics",
    "recent",
    "find",
    "tools",
    "skills",
    "files",
    "topics",
    "stats",
    "index",
    "search",
    "resume",
    "activity",
}


def _format_resume_meta(r: dict) -> str:
    meta = []
    if r.get("start_time"):
        meta.append(r["start_time"][:16])
    if r.get("source_env"):
        meta.append(_env_label(r["source_env"]))
    if r.get("active_minutes") is not None:
        meta.append(f"{r['active_minutes']}min active")
    return " · ".join(meta)


def _format_resume_messages(file_path: str | None) -> list[str]:
    ctx = last_messages(file_path) if file_path else {"user_prompts": [], "last_assistant": None}
    lines = []
    if ctx["user_prompts"]:
        lines.append("│")
        lines.extend(f"│  🧑 {p[:200].replace(chr(10), ' ')}" for p in ctx["user_prompts"])
    if ctx["last_assistant"]:
        lines.append("│")
        lines.append(f"│  🤖 {ctx['last_assistant'][:400].replace(chr(10), ' ')}")
    return lines


def _format_resume_files(files: list[dict]) -> list[str]:
    if not files:
        return []
    lines = ["│", "│  Files touched:"]
    lines.extend(f"│    {fr['op']:12s}  {fr['path']}" for fr in files[:8])
    return lines


def _format_resume_entry(r: dict, searcher: SessionSearch) -> str:
    """One session's "where did we leave off" card for `sessions resume` (N3,
    serves UC5). Kept out of main()'s dispatch so the already-oversized
    dispatch function doesn't absorb this block's branches too."""
    title = r.get("title_display") or r.get("title") or "(unnamed)"
    lines = [f"\n╭─── {title} {'─' * max(1, 44 - len(title))}", f"│ {_format_resume_meta(r)}"]
    lines.extend(_format_resume_messages(r.get("file_path")))
    lines.extend(_format_resume_files(searcher.files_usage(session_id=r["session_id"])))

    summary = searcher.latest_compaction_summary(r["session_id"])
    if summary:
        lines.append("│")
        lines.append(f"│  Last compaction summary: {summary.replace(chr(10), ' ')}")

    lines.append("│")
    lines.append(f"│  → {_resume_command(r)}")
    lines.append(f"╰{'─' * 48}")
    return "\n".join(lines)


def _minutes_to_hhmm(minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return f"{h:02d}:{m:02d}"


def _activity_date_range(args) -> tuple[str | None, str | None]:
    """Resolve --week/--last-week/--from/--to into (start, end) ISO dates."""
    if args.from_date or args.to_date:
        return args.from_date, args.to_date
    today = datetime.now().date()
    if args.last_week:
        return (today - timedelta(days=13)).isoformat(), (today - timedelta(days=7)).isoformat()
    if args.week:
        return (today - timedelta(days=6)).isoformat(), today.isoformat()
    return None, None


def _print_activity_table(rows: list[dict], group_cols: list[str]) -> None:
    for r in rows:
        label = " / ".join(str(r[c]) for c in group_cols)
        hhmm = _minutes_to_hhmm(r["active_minutes"] or 0)
        print(f"  {label:30s}  {hhmm}  ({r['session_count']} sessions)  {r.get('titles') or ''}"[:160])


def _write_csv_rows(header: list[str], rows: list[list[str]]) -> None:
    """Proper CSV quoting (csv.writer) -- a naive comma-join breaks as soon as
    a title or a multi-client bucket contains a comma, which real session
    data does."""
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)


def _print_activity_freshbooks(rows: list[dict]) -> None:
    out_rows = []
    for r in rows:
        date = r.get("day", "")
        hhmm = _minutes_to_hhmm(r["active_minutes"] or 0)
        client_project = r.get("clients") or r.get("projects") or ""
        description = r.get("titles") or ""
        out_rows.append([date, hhmm, client_project, description])
    _write_csv_rows(["Date", "Duration", "Client/Project", "Description"], out_rows)


def _print_activity_csv(rows: list[dict], group_cols: list[str]) -> None:
    out_rows = []
    for r in rows:
        vals = [str(r[c]) for c in group_cols]
        vals += [
            str(r["active_minutes"] or 0),
            _minutes_to_hhmm(r["active_minutes"] or 0),
            str(r["session_count"]),
            r.get("titles") or "",
        ]
        out_rows.append(vals)
    _write_csv_rows([*group_cols, "active_minutes", "duration", "session_count", "description"], out_rows)


def _print_activity_md(rows: list[dict], group_cols: list[str]) -> None:
    print("| " + " | ".join([*group_cols, "duration", "sessions"]) + " |")
    print("|" + "---|" * (len(group_cols) + 2))
    for r in rows:
        vals = [str(r[c]) for c in group_cols]
        print("| " + " | ".join([*vals, _minutes_to_hhmm(r["active_minutes"] or 0), str(r["session_count"])]) + " |")


def _print_activity(rows: list[dict], group_cols: list[str], fmt: str) -> None:
    """Render `sessions activity` rows in the requested --format (N5, serves
    UC3). Kept out of main() so this dispatch doesn't pile its branches onto
    the already-oversized dispatch function."""
    if fmt == "json":
        import json as _json

        print(_json.dumps(rows, indent=2))
    elif fmt == "csv":
        _print_activity_csv(rows, group_cols)
    elif fmt == "md":
        _print_activity_md(rows, group_cols)
    elif fmt == "freshbooks":
        _print_activity_freshbooks(rows)
    elif not rows:
        print("No activity in range.")
    else:
        _print_activity_table(rows, group_cols)


def _resolve_dot_project(args) -> None:
    """If --project was given as '.', resolve the current folder's git-root (or
    plain) identity and route it through the exact `project_id` filter instead of
    the substring `--project` one, which `.` would rarely match (F5, fixes B6/G6
    -- `sessions find --project .`). Sets `args.project_id`; clears `args.project`
    so the two filters don't conflict."""
    if getattr(args, "project", None) != ".":
        return
    import os

    try:
        from session_index.indexer import resolve_project_identity
    except ImportError:
        try:
            from .indexer import resolve_project_identity
        except ImportError:
            from indexer import resolve_project_identity
    project_id, _ = resolve_project_identity(os.getcwd())
    args.project = None
    args.project_id = project_id


def main():
    import argparse

    parser = argparse.ArgumentParser(
        prog="sessions",
        description="Search and analyze your Claude Code sessions",
        usage='sessions "query" | sessions <command> [options]',
    )
    parser.add_argument("--db-path", type=str, default=None, help="Path to sessions.db (overrides config)")
    parser.add_argument(
        "--projects-dir",
        action="append",
        dest="projects_dirs",
        metavar="PATH",
        help="Projects directory to index (repeatable; overrides config)",
    )

    subparsers = parser.add_subparsers(dest="command")

    # search (also the default when no subcommand given)
    sp = subparsers.add_parser("search", help="Full-text search")
    sp.add_argument("query", help="Search query")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.add_argument("--context", action="store_true", help="Show conversation exchanges inline")
    sp.add_argument("--mine", action="store_true", help="Search only your own messages")
    sp.add_argument("--claude", action="store_true", help="Search only Claude's replies")

    # context
    sp = subparsers.add_parser("context", help="Conversation context for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")
    sp.add_argument("query", nargs="?", default=None, help="Filter to matching exchanges")
    sp.add_argument("-n", "--limit", type=int, default=10, help="Max exchanges")

    # analytics
    sp = subparsers.add_parser("analytics", help="Session analytics")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--week", action="store_true", help="This week only")
    sp.add_argument("--month", action="store_true", help="This month only")
    sp.add_argument(
        "--env", metavar="ENV", help='Filter to a specific Claude environment (substring match, or "current")'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")

    # recent
    sp = subparsers.add_parser("recent", help="Recent sessions")
    sp.add_argument("n", nargs="?", type=int, default=10)
    sp.add_argument(
        "--env", metavar="ENV", help='Filter to a specific Claude environment (substring match, or "current")'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")

    # find
    sp = subparsers.add_parser("find", help="Filter sessions")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--tag", help="Filter by tag")
    sp.add_argument("--tool", help="Filter by tool used")
    sp.add_argument("--agent", help="Filter by agent used")
    sp.add_argument("--skill", help="Filter by skill/slash-command used")
    sp.add_argument("--file", help="Filter by file path touched (substring)")
    sp.add_argument("--date", help="Filter by date (YYYY-MM-DD)")
    sp.add_argument("--week", action="store_true", help="Last 7 days")
    sp.add_argument("--days", type=int, help="Last N days")
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--exclude-project", help="Exclude a project from results")
    sp.add_argument("--compacted", action="store_true", help="Only compacted sessions")
    sp.add_argument(
        "--env", metavar="ENV", help='Filter to a specific Claude environment (substring match, or "current")'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)

    # tools
    sp = subparsers.add_parser("tools", help="Tool usage")
    sp.add_argument("tool_name", nargs="?", help="Specific tool")

    # skills
    sp = subparsers.add_parser("skills", help="Skill/slash-command usage")
    sp.add_argument("skill_name", nargs="?", help="Specific skill or slash command")

    # files
    sp = subparsers.add_parser("files", help="Files touched")
    sp.add_argument("path", nargs="?", help="File path substring")
    sp.add_argument("--session", metavar="ID", help="List files touched in one session")
    sp.add_argument("-n", "--limit", type=int, default=20)

    # activity
    sp = subparsers.add_parser("activity", help="Active time by day/project (serves UC3)")
    sp.add_argument("--week", action="store_true", help="Last 7 days")
    sp.add_argument("--last-week", action="store_true", help="The 7 days before that")
    sp.add_argument("--from", dest="from_date", metavar="DATE", help="Start date (YYYY-MM-DD)")
    sp.add_argument("--to", dest="to_date", metavar="DATE", help="End date (YYYY-MM-DD)")
    sp.add_argument("--by", default="day", help="Group by: day, project, or day,project")
    sp.add_argument(
        "--format", default="table", choices=["table", "csv", "json", "md", "freshbooks"], help="Output format"
    )
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")

    # resume
    sp = subparsers.add_parser("resume", help="Where did we leave off, per project/branch")
    sp.add_argument("--project", help='Filter by project, or "." for the current folder')
    sp.add_argument("--branch", help="Filter by git branch")
    sp.add_argument("-n", "--limit", type=int, default=3)

    # topics
    sp = subparsers.add_parser("topics", help="Topic timeline for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")

    # stats
    subparsers.add_parser("stats", help="Database overview")

    # index
    sp = subparsers.add_parser("index", help="Index sessions")
    sp.add_argument("--backfill", action="store_true", help="Re-index everything")
    sp.add_argument(
        "--force", action="store_true", help="Re-parse every session regardless of file hash or parser version"
    )
    sp.add_argument("--session", metavar="ID", help="Index a single session")

    # --- Default to search if first arg isn't a subcommand ---
    # Intercept before argparse: if the first real arg isn't a known
    # subcommand or flag, treat the whole thing as a search query.
    raw_args = sys.argv[1:]
    if raw_args and raw_args[0] not in SUBCOMMANDS and not raw_args[0].startswith("-"):
        # Bare text = search. Rebuild as: search "the query" [flags]
        # Once we hit a flag (starts with -), everything after is flags/values.
        query_parts = []
        flags = []
        in_flags = False
        for arg in raw_args:
            if arg.startswith("-"):
                in_flags = True
            if in_flags:
                flags.append(arg)
            else:
                query_parts.append(arg)
        sys.argv = [sys.argv[0], "search", " ".join(query_parts)] + flags

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(0)

    import os

    _resolve_dot_project(args)

    # Resolve paths
    db_path = Path(args.db_path) if args.db_path else config.get_db_path()
    projects_dirs = config.get_projects_dirs(overrides=getattr(args, "projects_dirs", None))
    config.ensure_indexed(db_path)

    # Resolve --env current → CLAUDE_CONFIG_DIR
    def resolve_env(env_arg: str) -> str:
        if env_arg == "current":
            claude_config = os.environ.get("CLAUDE_CONFIG_DIR")
            if not claude_config:
                print("Error: --env current requires CLAUDE_CONFIG_DIR to be set", file=sys.stderr)
                sys.exit(1)
            return str(Path(claude_config).expanduser())
        return env_arg

    # --- Dispatch ---

    if args.command == "search":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            results = searcher.search(args.query, args.limit, mine=args.mine, claude=args.claude)
            if not results:
                print(f"No results for: {args.query}")
                return
            print(f'\n🔍 {len(results)} results for "{args.query}"\n')
            for r in results:
                print(format_result(r))
                if args.context:
                    ctx = get_context(r["session_id"], query=args.query, limit=3, db_path=db_path)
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
        finally:
            searcher.close()

    elif args.command == "context":
        result = get_context(args.session_id, query=args.query, limit=args.limit, db_path=db_path)
        print(format_context(result))

    elif args.command == "analytics":
        env = resolve_env(args.env) if getattr(args, "env", None) else None
        result = analytics(
            client=args.client,
            project=args.project,
            project_id=getattr(args, "project_id", None),
            week=args.week,
            month=args.month,
            env=env,
            include_automated=args.include_automated,
            db_path=db_path,
        )
        print(format_analytics(result))

    elif args.command == "recent":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            env = resolve_env(args.env) if getattr(args, "env", None) else None
            results = searcher.recent(args.n, env=env, include_automated=args.include_automated)
            print(f"\n📋 Last {len(results)} sessions\n")
            for r in results:
                print(format_result(r))
                print()
        finally:
            searcher.close()

    elif args.command == "find":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            env = resolve_env(args.env) if getattr(args, "env", None) else None
            results = searcher.find(
                client=args.client,
                tag=args.tag,
                tool=args.tool,
                agent=args.agent,
                skill=args.skill,
                file=args.file,
                date=args.date,
                week=args.week,
                days=getattr(args, "days", None),
                project=args.project,
                project_id=getattr(args, "project_id", None),
                exclude_project=getattr(args, "exclude_project", None),
                has_compaction=True if args.compacted else None,
                env=env,
                include_automated=args.include_automated,
                limit=args.limit,
            )
            if not results:
                print("No sessions match those filters.")
                return
            print(f"\n📋 {len(results)} sessions\n")
            for r in results:
                print(format_result(r))
                print()
        finally:
            searcher.close()

    elif args.command == "activity":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            start, end = _activity_date_range(args)
            group_cols = [c for c in args.by.split(",") if c in ("day", "project")] or ["day"]
            rows = searcher.activity(
                by=args.by,
                start=start,
                end=end,
                project=args.project,
                client=args.client,
                include_automated=args.include_automated,
            )
            _print_activity(rows, group_cols, args.format)
        finally:
            searcher.close()

    elif args.command == "resume":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            results = searcher.find(
                project=args.project,
                project_id=getattr(args, "project_id", None),
                branch=args.branch,
                limit=args.limit,
            )
            if not results:
                print("No matching sessions.")
            else:
                for r in results:
                    print(_format_resume_entry(r, searcher))
        finally:
            searcher.close()

    elif args.command == "tools":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            tool_name = getattr(args, "tool_name", None)
            results = searcher.tools_usage(tool_name)
            if tool_name:
                print(f"\n🔧 Sessions using '{tool_name}'\n")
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

    elif args.command == "skills":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            skill_name = getattr(args, "skill_name", None)
            results = searcher.skills_usage(skill_name)
            if skill_name:
                print(f"\n🧩 Sessions using '{skill_name}'\n")
                for r in results:
                    sid = r["session_id"][:8]
                    title = r.get("title_display") or r.get("title") or "(unnamed)"
                    print(f"  ◆ {sid} · {r['skill_name']} ({r['source']}) ×{r['use_count']}  {title}")
            else:
                print("\n🧩 Top skills/slash-commands across all sessions\n")
                for r in results:
                    print(
                        f"  {r['skill_name']:30s} ({r['source']:5s})  {r['total']:>5d} uses  "
                        f"({r['session_count']} sessions)"
                    )
        finally:
            searcher.close()

    elif args.command == "files":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
            session_arg = getattr(args, "session", None)
            results = searcher.files_usage(path_substring=args.path, session_id=session_arg, limit=args.limit)
            if not results:
                print("No matching files.")
            elif session_arg:
                print(f"\n📄 Files touched in {session_arg[:8]}\n")
                for r in results:
                    print(f"  {r['op']:12s}  ×{r['count']:<3d}  {r['path']}")
            else:
                print(f"\n📄 {len(results)} matches for '{args.path}'\n")
                for r in results:
                    sid = r["session_id"][:8]
                    title = r.get("title_display") or r.get("title") or "(unnamed)"
                    date = r["start_time"][:10] if r.get("start_time") else ""
                    print(f"  ◆ {sid} · {date} · {r['op']} ×{r['count']}  {r['path']}")
                    print(f"    {title}")
        finally:
            searcher.close()

    elif args.command == "topics":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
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
        finally:
            searcher.close()

    elif args.command == "stats":
        searcher = SessionSearch(db_path=db_path)
        searcher.connect()
        try:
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
        finally:
            searcher.close()

    elif args.command == "index":
        try:
            from session_index.indexer import SessionIndexer
        except ImportError:
            try:
                from .indexer import SessionIndexer
            except ImportError:
                from indexer import SessionIndexer

        indexer = SessionIndexer(db_path=db_path, projects_dirs=projects_dirs)
        indexer.connect()
        try:
            if args.backfill:
                indexer.backfill_all(force=args.force)
            elif args.session:
                if indexer.index_session(session_id=args.session):
                    print(f"Indexed: {args.session}")
                else:
                    print(f"Failed to index: {args.session}", file=sys.stderr)
                    sys.exit(1)
            else:
                stats = indexer.index_incremental(force=args.force)
                print(
                    f"Incremental: {stats['indexed']} new/updated, "
                    f"{stats['unchanged']} unchanged, {stats['errors']} errors"
                )
        finally:
            indexer.close()


if __name__ == "__main__":
    main()
