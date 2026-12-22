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
    sessions cost --week --by model             # tokens + cache-hit-rate per model
    sessions find --tool Task --week            # filter sessions
    sessions find --file setup-memory-workflow  # sessions that touched a path
    sessions files setup-memory-workflow        # sessions that touched a path, with op counts
    sessions files --session a5b111c6           # files touched in one session
    sessions audit first-tool --match basic-memory --within 10   # sessions that didn't start with it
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

import argparse
import csv
import os
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

try:
    from . import archive_admin, config, format_canary, records
    from .agents_cli import cmd_agents
    from .analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
    )
    from .cli_args import build_parser
    from .cli_tables import print_memory_report
    from .cli_usage import cmd_cost, cmd_files, cmd_friction, cmd_skills, cmd_tools, cost_since
    from .footprint_cli import cmd_footprint
    from .hooks_cli import cmd_hooks
    from .postmortem_cli import cmd_postmortem
    from .records import FoundSession, SearchHit
    from .resume import env_label, format_resume_entry
    from .search import AmbiguousSessionId, SessionSearch
    from .search_filters import env_dirs, env_matches, env_name
except ImportError:
    import archive_admin
    import config
    import format_canary
    import records
    from agents_cli import cmd_agents
    from analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
    )
    from cli_args import build_parser
    from cli_tables import print_memory_report
    from cli_usage import cmd_cost, cmd_files, cmd_friction, cmd_skills, cmd_tools, cost_since
    from footprint_cli import cmd_footprint
    from hooks_cli import cmd_hooks
    from postmortem_cli import cmd_postmortem
    from records import FoundSession, SearchHit
    from resume import env_label, format_resume_entry
    from search import AmbiguousSessionId, SessionSearch
    from search_filters import env_dirs, env_matches, env_name


SUBCOMMANDS = {
    "context",
    "analytics",
    "recent",
    "find",
    "tools",
    "skills",
    "files",
    "agents",
    "footprint",
    "hooks",
    "postmortem",
    "topics",
    "stats",
    "index",
    "search",
    "resume",
    "activity",
    "cost",
    "audit",
    "friction",
    "report",
    "archive",
    "doctor",
}


def _match_lines(r: SearchHit | FoundSession) -> list[str]:
    """The quoted snippet line, tagged with which role matched when it isn't the user's own text (N1, fixes G1),
    then the subagent it matched in, if any (A2 D8). find results have neither."""
    if not isinstance(r, SearchHit):
        return []
    snippet = r.snippet.replace(">>>", "").replace("<<<", "").replace("\n", " ")[:120]
    role = "prompt" if r.agent and r.matched_in == "user" else r.matched_in  # a child's prompt is Claude's
    tag = f" ({role})" if role and role != "user" else ""
    task = f": {' '.join(r.agent.description.split())[:80]}" if r.agent and r.agent.description else ""
    agent = [f"    ↳ in subagent {r.agent.agent_type or '?'} {r.agent.agent_id}{task}"] if r.agent else []
    return ([f'    "{snippet}"{tag}'] if snippet else []) + agent


def format_result(r: SearchHit | FoundSession, show_topics: bool = True) -> str:
    """Format a single search result for CLI output."""
    lines: list[str] = []

    # Title line with bullet
    sid = r.session.session_id[:8]
    title = r.session.title_display or r.session.title or "(unnamed)"
    if len(title) > 70:
        title = title[:67] + "..."
    lines.append(f"  ◆ {sid} · {title}")

    meta = _meta_parts(r.session)
    if meta:
        lines.append(f"    {' · '.join(meta)}")

    lines.extend(_match_lines(r))  # snippet and subagent (from FTS search)

    if show_topics and r.topics:
        lines.append(f"    topics: {' → '.join(t.topic for t in r.topics[:5])}")
    if r.session.tags:
        lines.append(f"    [{r.session.tags}]")

    # Resume command — visually distinct as an action
    lines.append(f"    → claude --resume {r.session.session_id}")

    return "\n".join(lines)


def _meta_parts(s: records.SearchSession | records.FindSession) -> list[str]:
    """A result card's metadata line: date, env, project, client, exchanges, duration, compacted; each if set."""
    parts = [
        s.start_time[:10] if s.start_time else None,
        env_label(s.source_env) if s.source_env else None,
        s.project_name,
        s.client,
        f"{s.exchange_count} exchanges" if s.exchange_count else None,
        f"{s.duration_minutes}min" if s.duration_minutes else None,
        "compacted" if s.has_compaction else None,
    ]
    return [p for p in parts if p]


def _minutes_to_hhmm(minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return f"{h:02d}:{m:02d}"


def _activity_date_range(a: records.ActivityArgs) -> tuple[str | None, str | None]:
    """Resolve --week/--last-week/--from/--to into (start, end) ISO dates."""
    if a.from_date or a.to_date:
        return a.from_date, a.to_date
    today = datetime.now().date()
    if a.last_week:
        return (today - timedelta(days=13)).isoformat(), (today - timedelta(days=7)).isoformat()
    if a.week:
        return (today - timedelta(days=6)).isoformat(), today.isoformat()
    return None, None


def _print_activity_table(rows: list[records.ActivityRow], dims: tuple[records.ActivityDim, ...]) -> None:
    for r in rows:
        label = " / ".join(str(r.dim(d)) for d in dims)
        hhmm = _minutes_to_hhmm(r.active_minutes or 0)
        print(f"  {label:30s}  {hhmm}  ({r.session_count} sessions)  {r.titles or ''}"[:160])


def _write_csv_rows(header: list[str], rows: list[list[str]]) -> None:
    """Proper CSV quoting (csv.writer) -- a naive comma-join breaks as soon as
    a title or a multi-client bucket contains a comma, which real session
    data does."""
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)


def _print_activity_freshbooks(rows: list[records.ActivityRow]) -> None:
    out_rows: list[list[str]] = []
    for r in rows:
        date = r.day or ""
        hhmm = _minutes_to_hhmm(r.active_minutes or 0)
        client_project = r.clients or r.projects or ""
        description = r.titles or ""
        out_rows.append([date, hhmm, client_project, description])
    _write_csv_rows(["Date", "Duration", "Client/Project", "Description"], out_rows)


def _print_activity_csv(rows: list[records.ActivityRow], dims: tuple[records.ActivityDim, ...]) -> None:
    out_rows: list[list[str]] = []
    for r in rows:
        vals = [str(r.dim(d)) for d in dims]
        vals += [
            str(r.active_minutes or 0),
            _minutes_to_hhmm(r.active_minutes or 0),
            str(r.session_count),
            r.titles or "",
        ]
        out_rows.append(vals)
    _write_csv_rows([*(d.value for d in dims), "active_minutes", "duration", "session_count", "description"], out_rows)


def _print_activity_md(rows: list[records.ActivityRow], dims: tuple[records.ActivityDim, ...]) -> None:
    print("| " + " | ".join([*(d.value for d in dims), "duration", "sessions"]) + " |")
    print("|" + "---|" * (len(dims) + 2))
    for r in rows:
        vals = [str(r.dim(d)) for d in dims]
        print("| " + " | ".join([*vals, _minutes_to_hhmm(r.active_minutes or 0), str(r.session_count)]) + " |")


def _print_activity(
    rows: list[records.ActivityRow], dims: tuple[records.ActivityDim, ...], fmt: records.ActivityFormat
) -> None:
    """Render `sessions activity` rows in the requested --format (N5, serves UC3)."""
    if fmt == records.ActivityFormat.JSON:
        import json as _json

        print(_json.dumps([r.to_json(dims) for r in rows], indent=2))
    elif fmt == records.ActivityFormat.CSV:
        _print_activity_csv(rows, dims)
    elif fmt == records.ActivityFormat.MD:
        _print_activity_md(rows, dims)
    elif fmt == records.ActivityFormat.FRESHBOOKS:
        _print_activity_freshbooks(rows)
    elif not rows:
        print("No activity in range.")
    else:
        _print_activity_table(rows, dims)


def _resolve_dot_project(args: argparse.Namespace) -> None:
    """If --project was given as '.', resolve the current folder's git-root (or
    plain) identity and route it through the exact `project_id` filter instead of
    the substring `--project` one, which `.` would rarely match (F5, fixes B6/G6
    -- `sessions find --project .`). Sets `args.project_id` (None unless '.') on every
    namespace with a `project`; clears `args.project` so the two filters don't conflict."""
    if "project" in vars(args):
        args.project_id = None
    if vars(args).get("project") != ".":
        return

    try:
        from session_index.project_identity import resolve_project_identity
    except ImportError:
        try:
            from .project_identity import resolve_project_identity
        except ImportError:
            from project_identity import resolve_project_identity
    project_id, _ = resolve_project_identity(os.getcwd())
    args.project = None
    args.project_id = project_id


def _resolve_env(env_arg: str, db_path) -> str:
    """Resolve --env: `current` -> CLAUDE_CONFIG_DIR and any path -> an absolute
    path (a path matching no indexed environment warns, listing the known ones);
    a name must be one of the indexed environments' names (exit 1 otherwise)."""
    if env_arg == "current":
        claude_config = os.environ.get("CLAUDE_CONFIG_DIR")
        if not claude_config:
            print("Error: --env current requires CLAUDE_CONFIG_DIR to be set", file=sys.stderr)
            sys.exit(1)
        return os.path.abspath(os.path.expanduser(claude_config))
    known = _indexed_env_dirs(db_path)
    if "/" in env_arg:
        path = os.path.abspath(os.path.expanduser(env_arg))
        if not any(env_matches(d, path) for d in known):
            print(
                f"Warning: No indexed sessions come from {path}. Known: {', '.join(known) or 'none'}", file=sys.stderr
            )
        return path
    names = sorted({env_name(d) for d in known})
    if env_arg not in names:
        print(f"Error: No environment named {env_arg!r}. Known: {', '.join(names) or 'none'}", file=sys.stderr)
        sys.exit(1)
    return env_arg


def _indexed_env_dirs(db_path) -> list[str]:
    searcher = SessionSearch(db_path=db_path)
    searcher.connect()
    try:
        return env_dirs(searcher.db)
    finally:
        searcher.close()


def _print_search_context(hit: SearchHit, query: str, db_path) -> None:
    """Inline conversation excerpts for one search result when --context is given, from the subagent's transcript
    when the best match is a child's (A2 D8). Kept out of _cmd_search so its complexity doesn't pile back up."""
    ctx = get_context(
        hit.session.session_id, query=query, limit=3, db_path=db_path, child=hit.agent and hit.agent.agent_id
    )
    for ex in ctx.exchanges if ctx.kind == "context" else ():
        ts = ex.timestamp[:16] if ex.timestamp else ""
        try:
            dt = datetime.fromisoformat(ts)
            ts_display = dt.strftime("%b %d, %H:%M")
        except (ValueError, TypeError):
            ts_display = ts
        print(f"    ┌─ {ts_display} {'─' * max(1, 36 - len(ts_display))}")
        user_preview = ex.user[:250].replace("\n", " ")
        asst_preview = ex.assistant[:250].replace("\n", " ")
        print(f"    │ 🧑 {user_preview}")
        print(f"    │ 🤖 {asst_preview}")
        print(f"    └{'─' * 42}")


def _cmd_search(args: argparse.Namespace) -> None:
    a = records.args_as(records.SearchArgs, args)
    if not a.query.strip():
        print("Search query is empty.", file=sys.stderr)
        sys.exit(2)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        results = searcher.search(a.query, a.limit, mine=a.mine, claude=a.claude, include_automated=a.include_automated)
        if not results:
            print(f"No results for: {a.query}")
            return
        print(f'\n🔍 {len(results)} results for "{a.query}"\n')
        for r in results:
            print(format_result(r))
            if a.context:
                _print_search_context(r, a.query, a.db_path)
            print()
    finally:
        searcher.close()


def _cmd_context(args: argparse.Namespace) -> None:
    a = records.args_as(records.ContextArgs, args)
    result = get_context(a.session_id, query=a.query, limit=a.limit, db_path=a.db_path)
    print(format_context(result))


def _cmd_analytics(args: argparse.Namespace) -> None:
    a = records.args_as(records.AnalyticsArgs, args)
    env = _resolve_env(a.env, a.db_path) if a.env else None
    result = analytics(
        client=a.client,
        project=a.project,
        project_id=a.project_id,
        week=a.week,
        month=a.month,
        env=env,
        include_automated=a.include_automated,
        db_path=a.db_path,
        price_table=config.get_price_table(),
    )
    print(format_analytics(result))


def _cmd_recent(args: argparse.Namespace) -> None:
    a = records.args_as(records.RecentArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        env = _resolve_env(a.env, a.db_path) if a.env else None
        results = searcher.recent(a.n, env=env, include_automated=a.include_automated)
        print(f"\n📋 Last {len(results)} sessions\n")
        for r in results:
            print(format_result(r))
            print()
    finally:
        searcher.close()


def _cmd_find(args: argparse.Namespace) -> None:
    a = records.args_as(records.FindArgs, args)
    searcher = SessionSearch(db_path=a.db_path, agents=a.agents)
    searcher.connect()
    try:
        env = _resolve_env(a.env, a.db_path) if a.env else None
        results = searcher.find(
            client=a.client,
            tag=a.tag,
            tool=a.tool,
            agent=a.agent,
            skill=a.skill,
            file=a.file,
            date=a.date,
            week=a.week,
            days=a.days,
            project=a.project,
            project_id=a.project_id,
            exclude_project=a.exclude_project,
            has_compaction=True if a.compacted else None,
            env=env,
            include_automated=a.include_automated,
            limit=a.limit,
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


def _cmd_activity(args: argparse.Namespace) -> None:
    a = records.args_as(records.ActivityArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        start, end = _activity_date_range(a)
        rows = searcher.activity(
            by=a.by,
            start=start,
            end=end,
            project=a.project,
            project_id=a.project_id,
            client=a.client,
            include_automated=a.include_automated,
        )
        _print_activity(rows, a.by, records.ActivityFormat(a.format))
    finally:
        searcher.close()


def _cmd_resume(args: argparse.Namespace) -> None:
    a = records.args_as(records.ResumeArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        results = searcher.find(
            project=a.project,
            project_id=a.project_id,
            branch=a.branch,
            include_automated=a.include_automated,
            limit=a.limit,
        )
        if not results:
            print("No matching sessions.")
        else:
            for r in results:
                print(format_resume_entry(r, searcher))
    finally:
        searcher.close()


def _cmd_audit_first_tool(args: argparse.Namespace) -> None:
    a = records.args_as(records.AuditFirstToolArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        results = searcher.first_tool_audit(
            a.match,
            within=a.within,
            before_edit=a.before_edit,
            project=a.project,
            project_id=a.project_id,
            include_automated=a.include_automated,
            limit=a.limit,
        )
        scope = f"first {a.within} tool calls" + (" before the first edit" if a.before_edit else "")
        if not results:
            print(f"No matching sessions lack '{a.match}' in their {scope}.")
            return
        print(f"\n🔎 {len(results)} sessions without '{a.match}' in their {scope}\n")
        for r in results:
            sid = r.session_id[:8]
            title = r.title_display or r.title or "(unnamed)"
            date = r.start_time[:10] if r.start_time else ""
            print(f"  ◆ {sid} · {date} · {r.project_name or ''}  {title}")
    finally:
        searcher.close()


def _cmd_report_memory(args: argparse.Namespace) -> None:
    a = records.args_as(records.ReportMemoryArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        since = cost_since(a.days)
        rows = searcher.memory_report(since=since, within=a.within, include_automated=a.include_automated)
        if not rows:
            print("No sessions with tool calls in range.")
            return
        print(f"\n🧠 basic-memory overhead, {f'last {a.days} days' if since else 'all time'}")
        print_memory_report(rows, a.within, a.limit)
    finally:
        searcher.close()


def _cmd_topics(args: argparse.Namespace) -> None:
    a = records.args_as(records.TopicsArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        sid = searcher.resolve_session_prefix(a.session_id)
        if sid is None:
            print(f"No session found matching: {a.session_id}")
            return

        topics = searcher.topics(sid)
        if not topics:
            print(f"No topics recorded for session {sid[:8]}")
            return

        session = searcher.session_header(sid)

        if session:
            title = session.title_display or "(unnamed)"
            print(f"\n╭─── {title} {'─' * max(1, 44 - len(title))}")
            meta: list[str] = []
            if session.start_time:
                meta.append(session.start_time[:16])
            if session.project_name:
                meta.append(session.project_name)
            print(f"│ {' · '.join(meta)}")
            print(f"╰{'─' * 48}")

        print(f"\n💬 Topic timeline ({len(topics)} entries)\n")
        for t in topics:
            ts = t.captured_at[:16] if t.captured_at else ""
            ex = f" (exchange {t.exchange_number})" if t.exchange_number else ""
            src = t.source
            print(f"  [{src:20s}] {ts}{ex}")
            print(f"                       {t.topic}")
            print()
    finally:
        searcher.close()


def _cmd_stats(args: argparse.Namespace) -> None:
    a = records.args_as(records.StatsArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        stats = searcher.stats()
        db = stats if stats.kind == "db_stats" else None  # tag, not isinstance: script mode can mix classes
        print("\n📊 Database overview")
        print(f"{'═' * 40}")
        print(f"  Sessions:  {db.total_sessions if db else 0}")
        print(f"  Topics:    {db.total_topics if db else 0}")
        print(f"  Tools:     {db.total_tools if db else 0} distinct")
        print(f"  Agents:    {db.total_agents if db else 0} distinct")
        if db and db.date_range.earliest:
            print(f"  Range:     {db.date_range.earliest} → {db.date_range.latest}")
        if db and db.by_project:
            print("\n  📁 By project")
            print(f"  {'─' * 36}")
            for name, cnt in list(db.by_project.items())[:10]:
                print(f"  {name:25s}  {cnt:>5d}")
        if db and db.top_tools:
            print("\n  🔧 Top tools")
            print(f"  {'─' * 36}")
            for name, cnt in list(db.top_tools.items())[:10]:
                print(f"  {name:25s}  {cnt:>5d}")
        print()
    finally:
        searcher.close()


def _cmd_index(args: argparse.Namespace) -> None:
    a = records.args_as(records.IndexArgs, args)
    try:
        from session_index.indexer import SessionIndexer
    except ImportError:
        try:
            from .indexer import SessionIndexer
        except ImportError:
            from indexer import SessionIndexer

    indexer = SessionIndexer(db_path=a.db_path, projects_dirs=list(a.projects_dirs))
    indexer.connect()
    try:
        if a.backfill:
            indexer.backfill_all(force=a.force)
        elif a.session:
            if indexer.index_session(session_id=a.session):
                print(f"Indexed: {a.session}")
            else:
                print(f"Failed to index: {a.session}", file=sys.stderr)
                sys.exit(1)
        else:
            stats = indexer.index_incremental(force=a.force)
            print(
                f"Incremental: {stats['indexed']} new/updated, {stats['unchanged']} unchanged, {stats['errors']} errors"
            )
    finally:
        indexer.close()


def _cmd_archive_status(args: argparse.Namespace) -> None:
    a = records.args_as(records.ArchiveStatusArgs, args)
    archive_admin.status(a.db_path, config.get_archive_dir())


def _cmd_archive_verify(args: argparse.Namespace) -> None:
    a = records.args_as(records.ArchiveVerifyArgs, args)
    if archive_admin.verify(a.db_path, config.get_archive_dir(), recompress=a.recompress, repair=a.repair):
        sys.exit(1)


def _cmd_doctor_format(args: argparse.Namespace) -> None:
    a = records.args_as(records.DoctorFormatArgs, args)
    if format_canary.doctor(a.db_path, show_all=a.show_all, ack=a.ack):
        sys.exit(1)


HANDLERS: dict[str, Callable[[argparse.Namespace], None]] = {
    "search": _cmd_search,
    "context": _cmd_context,
    "analytics": _cmd_analytics,
    "recent": _cmd_recent,
    "find": _cmd_find,
    "tools": cmd_tools,
    "skills": cmd_skills,
    "files": cmd_files,
    "agents": cmd_agents,
    "footprint": cmd_footprint,
    "hooks": cmd_hooks,
    "postmortem": cmd_postmortem,
    "activity": _cmd_activity,
    "cost": cmd_cost,
    "friction": cmd_friction,
    "resume": _cmd_resume,
    "audit first-tool": _cmd_audit_first_tool,
    "report memory": _cmd_report_memory,
    "topics": _cmd_topics,
    "stats": _cmd_stats,
    "index": _cmd_index,
    "archive status": _cmd_archive_status,
    "archive verify": _cmd_archive_verify,
    "doctor format": _cmd_doctor_format,
}


def _prepare_args(args: argparse.Namespace) -> None:
    """Shape the namespace as the argument records describe: `project_id` set (D3), the paths resolved."""
    _resolve_dot_project(args)
    args.db_path = Path(args.db_path) if args.db_path else config.get_db_path()
    args.projects_dirs = tuple(config.get_projects_dirs(overrides=args.projects_dirs))


def main() -> None:
    parser = build_parser(HANDLERS)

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

    config.report_problems()
    _prepare_args(args)  # ensure_indexed auto-backfills on first use
    config.ensure_indexed(args.db_path, projects_dirs=list(args.projects_dirs))

    try:
        args.func(args)
    except AmbiguousSessionId as err:
        print(err, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
