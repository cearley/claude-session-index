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
import shlex
import sys
from collections.abc import Collection
from datetime import datetime, timedelta
from pathlib import Path
from typing import cast

try:
    from . import config, records
    from .analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
        last_messages,
    )
    from .records import FileMatch, FindSession, FoundSession, MemoryUse, SearchHit, SessionFile
    from .search import AmbiguousSessionId, SessionSearch, env_dirs, env_matches, env_name, period_cutoff
except ImportError:
    import config
    import records
    from analyzer import (
        analytics,
        format_analytics,
        format_context,
        get_context,
        last_messages,
    )
    from records import FileMatch, FindSession, FoundSession, MemoryUse, SearchHit, SessionFile
    from search import AmbiguousSessionId, SessionSearch, env_dirs, env_matches, env_name, period_cutoff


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
    "cost",
    "audit",
    "friction",
    "report",
}


def _env_label(source_env: str) -> str:
    """Derive env:<name> label from a source_env path.

    /Users/craig/.claude-personal/projects → env:personal
    /Users/craig/.claude-work/projects     → env:work
    /Users/craig/.claude/projects          → env:claude
    Custom paths (e.g. /custom/sessions)  → env:sessions (last segment, no stripping)
    """
    return f"env:{env_name(source_env)}"


def _format_snippet_line(r: SearchHit | FoundSession) -> str | None:
    """The quoted snippet line, tagged with which role matched when it isn't the
    user's own text (N1, fixes G1). find results have no snippet."""
    if not isinstance(r, SearchHit) or not r.snippet:
        return None
    snippet = r.snippet.replace(">>>", "").replace("<<<", "").replace("\n", " ")[:120]
    matched_in = r.matched_in
    tag = f" ({matched_in})" if matched_in and matched_in != "user" else ""
    return f'    "{snippet}"{tag}'


def format_result(r: SearchHit | FoundSession, show_topics: bool = True) -> str:
    """Format a single search result for CLI output."""
    lines = []

    # Title line with bullet
    sid = r.session.session_id[:8]
    title = r.session.title_display or r.session.title or "(unnamed)"
    if len(title) > 70:
        title = title[:67] + "..."
    lines.append(f"  ◆ {sid} · {title}")

    # Metadata line
    meta = []
    if r.session.start_time:
        meta.append(r.session.start_time[:10])
    if r.session.source_env:
        meta.append(_env_label(r.session.source_env))
    if r.session.project_name:
        meta.append(r.session.project_name)
    if r.session.client:
        meta.append(r.session.client)
    if r.session.exchange_count:
        meta.append(f"{r.session.exchange_count} exchanges")
    if r.session.duration_minutes:
        meta.append(f"{r.session.duration_minutes}min")
    if r.session.has_compaction:
        meta.append("compacted")
    if meta:
        lines.append(f"    {' · '.join(meta)}")

    # Snippet (from FTS search)
    snippet_line = _format_snippet_line(r)
    if snippet_line:
        lines.append(snippet_line)

    # Topics
    if show_topics and r.topics:
        topic_strs = [t.topic for t in r.topics[:5]]
        if topic_strs:
            lines.append(f"    topics: {' → '.join(topic_strs)}")

    # Tags
    if r.session.tags:
        lines.append(f"    [{r.session.tags}]")

    # Resume command — visually distinct as an action
    lines.append(f"    → claude --resume {r.session.session_id}")

    return "\n".join(lines)


def _resume_command(r: FindSession) -> str:
    """The exact command to resume a session (N3, serves UC5): `cd <cwd> &&
    [CLAUDE_CONFIG_DIR=<env dir>] claude --resume <id>`. CLAUDE_CONFIG_DIR is
    left out for the default ~/.claude environment -- recognized by name, not
    by comparing against this machine's actual home directory, since the
    session being resumed may not be this machine's. Paths are shell-quoted,
    and the `cd` part is dropped when no cwd was recorded."""
    cwd = r.cwd
    cd = f"cd {shlex.quote(cwd)} && " if cwd else ""
    prefix = ""
    source_env = r.source_env
    if source_env:
        env_dir = source_env.rstrip("/")
        if env_dir.endswith("/projects"):
            env_dir = env_dir[: -len("/projects")]
        if not env_dir.endswith("/.claude"):
            prefix = f"CLAUDE_CONFIG_DIR={shlex.quote(env_dir)} "
    return f"{cd}{prefix}claude --resume {r.session_id}"


def _format_resume_meta(r: FindSession) -> str:
    meta: list[str] = []
    if r.start_time:
        meta.append(r.start_time[:16])
    if r.source_env:
        meta.append(_env_label(r.source_env))
    if r.active_minutes is not None:
        meta.append(f"{r.active_minutes}min active")
    return " · ".join(meta)


def _format_resume_messages(file_path: str | None) -> list[str]:
    ctx = last_messages(file_path) if file_path else records.LastMessages(user_prompts=(), last_assistant=None)
    lines: list[str] = []
    if ctx.user_prompts:
        lines.append("│")
        lines.extend(f"│  🧑 {p[:200].replace(chr(10), ' ')}" for p in ctx.user_prompts)
    if ctx.last_assistant:
        lines.append("│")
        lines.append(f"│  🤖 {ctx.last_assistant[:400].replace(chr(10), ' ')}")
    return lines


def _format_resume_files(files: list[SessionFile]) -> list[str]:
    if not files:
        return []
    lines = ["│", "│  Files touched:"]
    lines.extend(f"│    {fr.op:12s}  {fr.path}" for fr in files[:8])
    return lines


def _format_resume_entry(found: FoundSession, searcher: SessionSearch) -> str:
    """One session's "where did we leave off" card for `sessions resume` (N3,
    serves UC5)."""
    r = found.session
    title = r.title_display or r.title or "(unnamed)"
    lines = [f"\n╭─── {title} {'─' * max(1, 44 - len(title))}", f"│ {_format_resume_meta(r)}"]
    lines.extend(_format_resume_messages(r.file_path))
    lines.extend(_format_resume_files(searcher.files_in_session(r.session_id)))

    summary = searcher.latest_compaction_summary(r.session_id)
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


def _cost_since(args) -> str | None:
    """Resolve --week/--month/--days into a UTC cutoff (search.period_cutoff)."""
    days = args.days or (7 if args.week else 30 if args.month else None)
    return period_cutoff(days) if days else None


def _positive_days(value: str) -> int:
    """argparse type for --days: a whole number of days, at least 1."""
    try:
        days = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from None
    if days < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1 (got {days}); omit --days for no cutoff")
    return days


def _activity_grouping(value: str) -> tuple[records.ActivityDim, ...]:
    """argparse type for activity --by: day, project, or both comma-separated."""
    parts = value.split(",")
    if not value or not set(parts) <= {d.value for d in records.ActivityDim} or len(set(parts)) != len(parts):
        raise argparse.ArgumentTypeError(f"{value!r}: use day, project, or day,project")
    return tuple(records.ActivityDim(p) for p in parts)


def _format_cost(cost: float | None, unpriced_models: Collection[str] | None) -> str:
    text = "n/a" if cost is None else f"${cost:,.2f}" if cost >= 1 else f"${cost:.4f}"
    return text + ("*" if unpriced_models else "")


def _print_cost_table(rows: list[records.CostLine], group: records.CostGrouping, show_cost: bool) -> None:
    """Render `sessions cost` rows (N4). The est_cost column only appears
    when a price table is configured -- omitted, not shown as zero."""
    header = f"  {group:40s} {'input':>12} {'output':>12} {'cache_write':>12} {'cache_read':>13} "
    header += f"{'hit%':>6} {'sessions':>8}"
    print(header + (f" {'est_cost':>10}" if show_cost else ""))
    for r in rows:
        label = r.row.label or "(none)"
        if group == records.CostGrouping.ENV:
            label = _env_label(label)
        rate = r.cache_hit_rate
        line = (
            f"  {label[:40]:40s} {r.row.input_tokens:>12,} {r.row.output_tokens:>12,} "
            f"{r.row.cache_creation_input_tokens:>12,} {r.row.cache_read_input_tokens:>13,} "
            f"{'-' if rate is None else f'{rate * 100:.1f}%':>6} {r.row.session_count:>8}"
        )
        print(line + (f" {_format_cost(r.estimated_cost, r.unpriced_models):>10}" if show_cost else ""))
    if show_cost and any(r.unpriced_models for r in rows):
        print("\n  * excludes models not in price_table")


def _print_friction_table(rows: list[records.FrictionRow], group: records.FrictionGrouping) -> None:
    """Render `sessions friction` rows (N8): each signal column is the
    number of sessions with at least one occurrence, out of `sessions`."""
    print(f"  {group:40s} {'sessions':>8} {'interrupt':>9} {'tool_error':>10} {'ask_user':>8} {'correction':>10}")
    for r in rows:
        label = r.label or "(none)"
        print(
            f"  {label[:40]:40s} {r.session_count:>8} {r.interrupted:>9} {r.tool_errored:>10} "
            f"{r.asked_user:>8} {r.corrected:>10}"
        )
    print("\n  Signal columns count sessions with at least one occurrence.")


def _print_memory_report(rows: list[MemoryUse], within: int, limit: int) -> None:
    """Render `sessions report memory` (N9): window totals, then the
    sessions that used basic-memory, most calls first."""
    used = [r for r in rows if r.memory_calls]
    memory = sum(r.memory_calls for r in rows)
    tools = sum(r.tool_calls for r in rows)
    early = sum(r.memory_first_k for r in rows)
    print(f"\n  {len(used)} of {len(rows)} sessions used basic-memory")
    print(f"  {memory} of {tools} tool calls ({memory / tools * 100:.1f}%) were basic-memory calls;")
    print(f"  {early} within the first {within} tool calls of their session\n")
    first_col = f"first {within}"
    print(f"  {'session':8s}  {'date':10s} {'memory':>6} {'tools':>6} {'share':>6} {first_col:>8}  title")
    for r in used[:limit]:
        title = r.title_display or r.title or "(unnamed)"
        date = r.start_time[:10] if r.start_time else ""
        share = r.memory_calls / r.tool_calls * 100
        print(
            f"  {r.session_id[:8]:8s}  {date:10s} {r.memory_calls:>6} {r.tool_calls:>6} "
            f"{share:>5.1f}% {r.memory_first_k:>8}  {title[:60]}"
        )
    print("\n  Token cost per call isn't shown: tool-result sizes aren't indexed.")


def _resolve_dot_project(args) -> None:
    """If --project was given as '.', resolve the current folder's git-root (or
    plain) identity and route it through the exact `project_id` filter instead of
    the substring `--project` one, which `.` would rarely match (F5, fixes B6/G6
    -- `sessions find --project .`). Sets `args.project_id`; clears `args.project`
    so the two filters don't conflict."""
    if getattr(args, "project", None) != ".":
        return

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


def _print_search_context(session_id: str, query: str, db_path) -> None:
    """Inline conversation excerpts for one search result when --context is
    given. Kept out of _cmd_search so its complexity doesn't pile back up
    the way main()'s dispatch did before the flatten."""
    ctx = get_context(session_id, query=query, limit=3, db_path=db_path)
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


def _cmd_search(args) -> None:
    if not args.query.strip():
        print("Search query is empty.", file=sys.stderr)
        sys.exit(2)
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        results = searcher.search(
            args.query, args.limit, mine=args.mine, claude=args.claude, include_automated=args.include_automated
        )
        if not results:
            print(f"No results for: {args.query}")
            return
        print(f'\n🔍 {len(results)} results for "{args.query}"\n')
        for r in results:
            print(format_result(r))
            if args.context:
                _print_search_context(r.session.session_id, args.query, args.db_path)
            print()
    finally:
        searcher.close()


def _cmd_context(args) -> None:
    result = get_context(args.session_id, query=args.query, limit=args.limit, db_path=args.db_path)
    print(format_context(result))


def _cmd_analytics(args) -> None:
    env = _resolve_env(args.env, args.db_path) if getattr(args, "env", None) else None
    result = analytics(
        client=args.client,
        project=args.project,
        project_id=getattr(args, "project_id", None),
        week=args.week,
        month=args.month,
        env=env,
        include_automated=args.include_automated,
        db_path=args.db_path,
        price_table=config.get_price_table(),
    )
    print(format_analytics(result))


def _cmd_recent(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        env = _resolve_env(args.env, args.db_path) if getattr(args, "env", None) else None
        results = searcher.recent(args.n, env=env, include_automated=args.include_automated)
        print(f"\n📋 Last {len(results)} sessions\n")
        for r in results:
            print(format_result(r))
            print()
    finally:
        searcher.close()


def _cmd_find(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        env = _resolve_env(args.env, args.db_path) if getattr(args, "env", None) else None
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


def _cmd_activity(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        start, end = _activity_date_range(args)
        dims = cast("tuple[records.ActivityDim, ...]", args.by)  # _activity_grouping's result
        rows = searcher.activity(
            by=dims,
            start=start,
            end=end,
            project=args.project,
            project_id=getattr(args, "project_id", None),
            client=args.client,
            include_automated=args.include_automated,
        )
        _print_activity(rows, dims, records.ActivityFormat(args.format))
    finally:
        searcher.close()


def _cmd_cost(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        price_table = config.get_price_table()
        group = records.CostGrouping(args.by)
        rows = searcher.cost(
            by=group, since=_cost_since(args), include_automated=args.include_automated, price_table=price_table
        )
        if not rows:
            print("No token usage in range.")
            return
        _print_cost_table(rows, group, show_cost=bool(price_table))
    finally:
        searcher.close()


def _cmd_friction(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        group = records.FrictionGrouping(args.by)
        rows = searcher.friction(by=group, since=_cost_since(args), include_automated=args.include_automated)
        if not rows:
            print("No sessions in range.")
            return
        _print_friction_table(rows, group)
    finally:
        searcher.close()


def _cmd_resume(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        results = searcher.find(
            project=args.project,
            project_id=getattr(args, "project_id", None),
            branch=args.branch,
            include_automated=args.include_automated,
            limit=args.limit,
        )
        if not results:
            print("No matching sessions.")
        else:
            for r in results:
                print(_format_resume_entry(r, searcher))
    finally:
        searcher.close()


def _cmd_tools(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        tool_name = getattr(args, "tool_name", None)
        if tool_name:
            print(f"\n🔧 Sessions using '{tool_name}'\n")
            for r in searcher.sessions_using_tool(tool_name):
                sid = r.session_id[:8]
                title = r.title_display or r.title or "(unnamed)"
                print(f"  ◆ {sid} · {r.tool_name} ×{r.use_count}  {title}")
        else:
            print("\n🔧 Top tools across all sessions\n")
            for t in searcher.top_tools():
                print(f"  {t.tool_name:25s}  {t.total:>6d} uses  ({t.session_count} sessions)")
    finally:
        searcher.close()


def _cmd_skills(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        skill_name = getattr(args, "skill_name", None)
        if skill_name:
            print(f"\n🧩 Sessions using '{skill_name}'\n")
            for r in searcher.sessions_using_skill(skill_name):
                sid = r.session_id[:8]
                title = r.title_display or r.title or "(unnamed)"
                print(f"  ◆ {sid} · {r.skill_name} ({r.source}) ×{r.use_count}  {title}")
        else:
            print("\n🧩 Top skills/slash-commands across all sessions\n")
            for t in searcher.top_skills():
                print(f"  {t.skill_name:30s} ({t.source:5s})  {t.total:>5d} uses  ({t.session_count} sessions)")
    finally:
        searcher.close()


def _cmd_files(args: argparse.Namespace) -> None:
    session_arg = getattr(args, "session", None)
    if not args.path and not session_arg:
        print("Give a path substring or --session <ID>.", file=sys.stderr)
        sys.exit(2)
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    session_id = None
    files: list[SessionFile] = []
    matches: list[FileMatch] = []
    try:
        if session_arg:
            session_id = searcher.resolve_session_prefix(session_arg)
            files = searcher.files_in_session(session_id) if session_id else []
        else:
            matches = searcher.sessions_touching_path(
                args.path, limit=args.limit, include_automated=args.include_automated
            )
    finally:
        searcher.close()
    if not files and not matches:
        print("No matching files.")
    elif session_id:
        _print_session_files(session_id, files)
    else:
        _print_file_matches(args.path, matches)


def _print_session_files(session_id: str, results: list[SessionFile]) -> None:
    print(f"\n📄 Files touched in {session_id[:8]}\n")
    for r in results:
        print(f"  {r.op:12s}  ×{r.count:<3d}  {r.path}")


def _print_file_matches(path: str, results: list[FileMatch]) -> None:
    print(f"\n📄 {len(results)} matches for '{path}'\n")
    for r in results:
        sid = r.session_id[:8]
        title = r.title_display or r.title or "(unnamed)"
        date = r.start_time[:10] if r.start_time else ""
        print(f"  ◆ {sid} · {date} · {r.op} ×{r.count}  {r.path}")
        print(f"    {title}")


def _cmd_audit_first_tool(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        results = searcher.first_tool_audit(
            args.match,
            within=args.within,
            before_edit=args.before_edit,
            project=args.project,
            project_id=getattr(args, "project_id", None),
            include_automated=args.include_automated,
            limit=args.limit,
        )
        scope = f"first {args.within} tool calls" + (" before the first edit" if args.before_edit else "")
        if not results:
            print(f"No matching sessions lack '{args.match}' in their {scope}.")
            return
        print(f"\n🔎 {len(results)} sessions without '{args.match}' in their {scope}\n")
        for r in results:
            sid = r.session_id[:8]
            title = r.title_display or r.title or "(unnamed)"
            date = r.start_time[:10] if r.start_time else ""
            print(f"  ◆ {sid} · {date} · {r.project_name or ''}  {title}")
    finally:
        searcher.close()


def _cmd_report_memory(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        since = _cost_since(args)
        rows = searcher.memory_report(since=since, within=args.within, include_automated=args.include_automated)
        if not rows:
            print("No sessions with tool calls in range.")
            return
        print(f"\n🧠 basic-memory overhead, {f'last {args.days} days' if since else 'all time'}")
        _print_memory_report(rows, args.within, args.limit)
    finally:
        searcher.close()


def _cmd_topics(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
    searcher.connect()
    try:
        sid = searcher.resolve_session_prefix(args.session_id)
        if sid is None:
            print(f"No session found matching: {args.session_id}")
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


def _cmd_stats(args) -> None:
    searcher = SessionSearch(db_path=args.db_path)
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


def _cmd_index(args) -> None:
    try:
        from session_index.indexer import SessionIndexer
    except ImportError:
        try:
            from .indexer import SessionIndexer
        except ImportError:
            from indexer import SessionIndexer

    indexer = SessionIndexer(db_path=args.db_path, projects_dirs=args.projects_dirs)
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
                f"Incremental: {stats['indexed']} new/updated, {stats['unchanged']} unchanged, {stats['errors']} errors"
            )
    finally:
        indexer.close()


def main():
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
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=_cmd_search)

    # context
    sp = subparsers.add_parser("context", help="Conversation context for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")
    sp.add_argument("query", nargs="?", default=None, help="Filter to matching exchanges")
    sp.add_argument("-n", "--limit", type=int, default=10, help="Max exchanges")
    sp.set_defaults(func=_cmd_context)

    # analytics
    sp = subparsers.add_parser("analytics", help="Session analytics")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--project", help="Filter by project")
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="Sessions active in the last 7 days")
    period.add_argument("--month", action="store_true", help="Sessions active in the last 30 days")
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=_cmd_analytics)

    # recent
    sp = subparsers.add_parser("recent", help="Recent sessions")
    sp.add_argument("n", nargs="?", type=int, default=10)
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=_cmd_recent)

    # find
    sp = subparsers.add_parser("find", help="Filter sessions")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--tag", help="Filter by tag")
    sp.add_argument("--tool", help="Filter by tool used")
    sp.add_argument("--agent", help="Filter by agent used")
    sp.add_argument("--skill", help="Filter by skill/slash-command used")
    sp.add_argument("--file", help="Filter by file path touched (substring)")
    sp.add_argument("--date", help="Filter by date (YYYY-MM-DD)")
    window = sp.add_mutually_exclusive_group()
    window.add_argument("--week", action="store_true", help="Sessions active in the last 7 days")
    window.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--exclude-project", help="Exclude a project from results")
    sp.add_argument("--compacted", action="store_true", help="Only compacted sessions")
    sp.add_argument(
        "--env", metavar="ENV", help='Environment name as shown in env:<name>, a config dir path, or "current"'
    )
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.set_defaults(func=_cmd_find)

    # tools
    sp = subparsers.add_parser("tools", help="Tool usage")
    sp.add_argument("tool_name", nargs="?", help="Specific tool")
    sp.set_defaults(func=_cmd_tools)

    # skills
    sp = subparsers.add_parser("skills", help="Skill/slash-command usage")
    sp.add_argument("skill_name", nargs="?", help="Specific skill or slash command")
    sp.set_defaults(func=_cmd_skills)

    # files
    sp = subparsers.add_parser("files", help="Files touched")
    sp.add_argument("path", nargs="?", help="File path substring")
    sp.add_argument("--session", metavar="ID", help="List files touched in one session")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20)
    sp.set_defaults(func=_cmd_files)

    # activity
    sp = subparsers.add_parser("activity", help="Active time by day/project (serves UC3)")
    sp.add_argument("--week", action="store_true", help="Last 7 days")
    sp.add_argument("--last-week", action="store_true", help="The 7 days before that")
    sp.add_argument("--from", dest="from_date", metavar="DATE", help="Start date (YYYY-MM-DD)")
    sp.add_argument("--to", dest="to_date", metavar="DATE", help="End date (YYYY-MM-DD)")
    sp.add_argument("--by", default="day", type=_activity_grouping, help="Group by: day, project, or day,project")
    sp.add_argument(
        "--format", default="table", choices=[e.value for e in records.ActivityFormat], help="Output format"
    )
    sp.add_argument("--project", help="Filter by project")
    sp.add_argument("--client", help="Filter by client")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=_cmd_activity)

    # cost
    sp = subparsers.add_parser(
        "cost",
        help="Token usage and cache-hit-rate (N4); est. cost once price_table is set in config",
    )
    period = sp.add_mutually_exclusive_group()
    period.add_argument("--week", action="store_true", help="Last 7 days")
    period.add_argument("--month", action="store_true", help="Last 30 days")
    period.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--by", default="model", choices=[e.value for e in records.CostGrouping], help="Group by")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.set_defaults(func=_cmd_cost)

    # friction (N8)
    sp = subparsers.add_parser("friction", help="Interrupts, tool errors, questions and corrections per project/skill")
    sp.add_argument("--by", default="project", choices=[e.value for e in records.FrictionGrouping], help="Group by")
    sp.add_argument("--days", type=_positive_days, help="Sessions active in the last N days")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    # _cost_since also reads --week/--month, which friction doesn't offer.
    sp.set_defaults(func=_cmd_friction, week=False, month=False)

    # resume
    sp = subparsers.add_parser("resume", help="Where did we leave off, per project/branch")
    sp.add_argument("--project", help='Filter by project, or "." for the current folder')
    sp.add_argument("--branch", help="Filter by git branch")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=3)
    sp.set_defaults(func=_cmd_resume)

    # audit (N7) -- questions answered from the ordered event log
    sp = subparsers.add_parser("audit", help="Audit tool-call order across sessions")
    audit_sub = sp.add_subparsers(dest="audit_command", required=True)
    sp = audit_sub.add_parser("first-tool", help="Sessions whose first N tool calls never matched a tool name")
    sp.add_argument("--match", required=True, help="Tool name substring, e.g. basic-memory")
    sp.add_argument("--within", type=int, default=10, help="How many leading tool calls to check (default 10)")
    sp.add_argument("--before-edit", action="store_true", help="Only count tool calls before the first file edit")
    sp.add_argument("--project", help='Filter by project, or "." for the current folder')
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=50)
    sp.set_defaults(func=_cmd_audit_first_tool)

    # report (N9) -- workflow-overhead reports built from the ordered event log
    sp = subparsers.add_parser("report", help="Workflow-overhead reports")
    report_sub = sp.add_subparsers(dest="report_command", required=True)
    sp = report_sub.add_parser("memory", help="basic-memory call count, share and early-call position per session")
    sp.add_argument("--days", type=_positive_days, default=30, help="Sessions active in the last N days (default 30)")
    sp.add_argument("--within", type=int, default=10, help="What counts as an early call (default: first 10)")
    sp.add_argument("--include-automated", action="store_true", help="Include scratch/SDK/near-empty sessions")
    sp.add_argument("-n", "--limit", type=int, default=20, help="Max sessions listed (default 20)")
    # _cost_since also reads --week/--month, which report memory doesn't offer.
    sp.set_defaults(func=_cmd_report_memory, week=False, month=False)

    # topics
    sp = subparsers.add_parser("topics", help="Topic timeline for a session")
    sp.add_argument("session_id", help="Session ID (full or prefix)")
    sp.set_defaults(func=_cmd_topics)

    # stats
    sp = subparsers.add_parser("stats", help="Database overview")
    sp.set_defaults(func=_cmd_stats)

    # index
    sp = subparsers.add_parser("index", help="Index sessions")
    sp.add_argument("--backfill", action="store_true", help="Re-index everything")
    sp.add_argument(
        "--force", action="store_true", help="Re-parse every session regardless of file hash or parser version"
    )
    sp.add_argument("--session", metavar="ID", help="Index a single session")
    sp.set_defaults(func=_cmd_index)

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

    _resolve_dot_project(args)
    config.report_problems()

    # Resolve paths; ensure_indexed auto-backfills on first use.
    args.db_path = Path(args.db_path) if args.db_path else config.get_db_path()
    args.projects_dirs = config.get_projects_dirs(overrides=getattr(args, "projects_dirs", None))
    config.ensure_indexed(args.db_path, projects_dirs=args.projects_dirs)

    try:
        args.func(args)
    except AmbiguousSessionId as err:
        print(err, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
