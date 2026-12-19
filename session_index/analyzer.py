#!/usr/bin/env python3
"""
Session analyzer — context retrieval and analytics.

Two capabilities on top of the session index:
  A. context   — read JSONL, extract full conversation exchanges around a match
  B. analytics — pure SQL aggregations (time per client, tool trends, etc.)

Cross-session synthesis (F7, fixes B8) is no longer a direct-API CLI command --
it's done in-session by Claude via the session-index skill, which spawns a
subagent to read matching sessions and synthesize. See skills/session-index/SKILL.md.

Importable module only -- cli.py is the CLI built on top of these functions
(the standalone `session-analyze` entry point now points at cli.main too --
see pyproject.toml).
"""

import json
import re
import sqlite3
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TypeVar

try:
    from . import config, records
    from . import text as text_rules
    from .search import (
        LAST_ACTIVE,
        PROJECT_JOIN,
        PROJECT_KEY,
        PROJECT_LABEL,
        Filters,
        estimate_costs,
        period_cutoff,
        resolve_session_id,
        usage_per_model,
    )
    from .sql import AnalyzerSQL, Template
    from .sql import connect as sql_connect
except ImportError:
    import config
    import records
    import text as text_rules
    from search import (
        LAST_ACTIVE,
        PROJECT_JOIN,
        PROJECT_KEY,
        PROJECT_LABEL,
        Filters,
        estimate_costs,
        period_cutoff,
        resolve_session_id,
        usage_per_model,
    )
    from sql import AnalyzerSQL, Template
    from sql import connect as sql_connect

_Row = TypeVar("_Row", records.EnvTime, records.ModelTokens)
_T = TypeVar("_T")
_Cell = Callable[[_T], str]
_Timed = records.ClientTime | records.ProjectTime | records.DayTrend | records.EnvTime
_Prices = Mapping[str, Mapping[str, float]]

# ---------------------------------------------------------------------------
# A. Context retrieval — JSONL parsing
# ---------------------------------------------------------------------------


def _summarize_tool_call(item: dict) -> str:
    """Collapse a tool_use block into a one-liner."""
    name = item.get("name", "unknown")
    inp = item.get("input", {})

    if name == "Read":
        return f"[Read: {inp.get('file_path', '?')}]"
    if name == "Edit":
        fp = inp.get("file_path", "?")
        old = (inp.get("old_string") or "")[:40]
        return f"[Edit: {fp} ({old}...)]"
    if name == "Write":
        return f"[Write: {inp.get('file_path', '?')}]"
    if name == "Bash":
        cmd = (inp.get("command") or "")[:60]
        return f"[Bash: {cmd}]"
    if name == "Task":
        desc = inp.get("description", "")
        atype = inp.get("subagent_type", "")
        return f'[Task: "{desc}" → {atype}]'
    if name == "Grep":
        return f"[Grep: {inp.get('pattern', '?')}]"
    if name == "Glob":
        return f"[Glob: {inp.get('pattern', '?')}]"
    if name == "WebFetch":
        return f"[WebFetch: {inp.get('url', '?')[:60]}]"
    if name == "WebSearch":
        return f"[WebSearch: {inp.get('query', '?')}]"
    return f"[{name}]"


def _extract_assistant_text(content) -> str:
    """Extract readable text from an assistant message's content blocks."""
    if isinstance(content, str):
        return content

    parts = []
    for block in content or []:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            text = block.get("text", "")
            if text and text != "(no content)":
                parts.append(text)
        elif block.get("type") == "tool_use":
            parts.append(_summarize_tool_call(block))

    return "\n".join(parts)


def _extract_user_text(content) -> str:
    """Extract readable text from a user message's content."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                texts.append(item.get("text", ""))
            elif isinstance(item, str):
                texts.append(item)
        return " ".join(texts)
    return str(content)


def extract_exchanges(
    session_path: str | Path, query: str | None = None, limit: int = 10, max_chars: int = 1000
) -> tuple[records.Exchange, ...]:
    """Extract user+assistant exchange pairs from JSONL.

    If query provided, only return exchanges where user message matches.
    """
    path = Path(session_path)
    if not path.exists():
        return ()

    # First pass: collect ordered entries
    entries = []
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                etype = entry.get("type")
                if etype not in ("user", "assistant"):
                    continue

                msg = entry.get("message", {})
                content = msg.get("content", "")
                ts = entry.get("timestamp", "")

                if etype == "user":
                    text = _extract_user_text(content)
                else:
                    text = _extract_assistant_text(content)

                entries.append(
                    {
                        "type": etype,
                        "text": text,
                        "timestamp": ts,
                    }
                )
    except Exception as e:
        print(f"Error reading {path}: {e}", file=sys.stderr)
        return ()

    # Pair consecutive user → assistant messages
    exchanges: list[dict[str, str]] = []
    i = 0
    while i < len(entries):
        if entries[i]["type"] == "user":
            user_text = entries[i]["text"]
            user_ts = entries[i]["timestamp"]
            assistant_text = ""

            # Collect all assistant messages until next user message
            j = i + 1
            assistant_parts = []
            while j < len(entries) and entries[j]["type"] == "assistant":
                assistant_parts.append(entries[j]["text"])
                j += 1
            assistant_text = "\n".join(assistant_parts)

            exchanges.append(
                {
                    "user": user_text,
                    "assistant": assistant_text,
                    "timestamp": user_ts,
                }
            )
            i = j
        else:
            i += 1

    # Filter by query if provided
    if query:
        # Try regex first, then substring, then individual words
        matched = None
        try:
            pattern = re.compile(query, re.IGNORECASE)
            matched = [ex for ex in exchanges if pattern.search(ex["user"]) or pattern.search(ex["assistant"])]
        except re.error:
            pass

        if not matched:
            q = query.lower()
            matched = [ex for ex in exchanges if q in ex["user"].lower() or q in ex["assistant"].lower()]

        # If exact match fails, try matching ANY word from the query
        if not matched:
            words = [w.lower() for w in query.split() if len(w) > 2]
            if words:
                matched = [
                    ex
                    for ex in exchanges
                    if any(w in ex["user"].lower() or w in ex["assistant"].lower() for w in words)
                ]

        exchanges = matched or []

    # Truncate long messages
    for ex in exchanges:
        if len(ex["user"]) > max_chars:
            ex["user"] = ex["user"][:max_chars] + "..."
        if len(ex["assistant"]) > max_chars:
            ex["assistant"] = ex["assistant"][:max_chars] + "..."

    return tuple(
        records.Exchange(user=ex["user"], assistant=ex["assistant"], timestamp=ex["timestamp"])
        for ex in exchanges[:limit]
    )


def last_messages(session_path: str | Path, n_user: int = 3) -> records.LastMessages:
    """The most recent cleaned user prompts and Claude's last substantial reply
    from a session's raw JSONL (N3, serves UC5's "where did we leave off").

    Reads the transcript directly rather than session_content (N1), which
    holds one concatenated blob per role and so can't recover individual
    messages or their order. Uses text.py's F1 cleaning rules, so "cleaned
    user prompt" means the same thing here as it does to the indexer.
    """
    path = Path(session_path)
    if not path.exists():
        return records.LastMessages(user_prompts=(), last_assistant=None)

    user_prompts: list[str] = []
    last_assistant = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            entry_type = entry.get("type")
            if entry_type == "user":
                cleaned = text_rules.clean_user_text(entry)
                if cleaned:
                    user_prompts.append(cleaned)
            elif entry_type == "assistant":
                msg = entry.get("message", {}) or {}
                reply = text_rules.extract_text_from_content(msg.get("content", "")).strip()
                if reply:
                    last_assistant = reply

    return records.LastMessages(user_prompts=tuple(user_prompts[-n_user:]), last_assistant=last_assistant)


def get_context(
    session_id: str, query: str | None = None, limit: int = 10, db_path: Path | None = None
) -> records.Context | records.ContextError:
    """Get conversation context for a session: its info and its (matching) exchanges."""
    if db_path is None:
        db_path = config.get_db_path()

    conn = sql_connect(db_path)

    try:
        resolved = resolve_session_id(conn, session_id)
        row = None
        if resolved is not None:
            row = conn.execute(AnalyzerSQL.context_session, (resolved,)).fetchone()
    finally:
        conn.close()

    if not row:
        return records.ContextError(error=f"Session not found: {session_id}")

    session_info = records.row_as(records.ContextSession, row)
    exchanges = extract_exchanges(session_info.file_path, query=query, limit=limit)
    return records.Context(session=session_info, query=query, exchanges=exchanges, total_matches=len(exchanges))


def format_context(result: records.Context | records.ContextError) -> str:
    """Format context result for CLI output."""
    if result.kind == "error":
        return result.error

    lines: list[str] = []
    s = result.session
    title = s.title_display or "(unnamed)"

    # Session header card
    lines.append(f"\n╭─── {title} {'─' * max(1, 44 - len(title))}")
    meta: list[str] = []
    if s.start_time:
        meta.append(s.start_time[:10])
    if s.project_name:
        meta.append(s.project_name)
    if s.exchange_count:
        meta.append(f"{s.exchange_count} exchanges")
    if s.duration_minutes:
        meta.append(f"{s.duration_minutes}min")
    lines.append(f"│ {' · '.join(meta)}")
    lines.append(f"│ → claude --resume {s.session_id}")
    lines.append(f"╰{'─' * 48}")

    if result.query:
        lines.append(f'\nMatching exchanges for "{result.query}":\n')
    else:
        lines.append(f"\nAll exchanges ({result.total_matches} shown):\n")

    for i, ex in enumerate(result.exchanges, 1):
        ts = ex.timestamp[:16] if ex.timestamp else ""
        try:
            dt = datetime.fromisoformat(ts)
            ts_display = dt.strftime("%b %d, %H:%M")
        except (ValueError, TypeError):
            ts_display = ts
        lines.append(f"  ┌─ {ts_display} {'─' * max(1, 40 - len(ts_display))}")
        lines.append("  │")

        # User message — first line gets emoji, rest indented
        user_lines = ex.user.split("\n")
        for j, ul in enumerate(user_lines):
            if j == 0:
                lines.append(f"  │  🧑 {ul}")
            else:
                lines.append(f"  │     {ul}")

        lines.append("  │")

        # Assistant message
        asst_lines = ex.assistant.split("\n")
        for j, al in enumerate(asst_lines):
            if j == 0:
                lines.append(f"  │  🤖 {al}")
            else:
                lines.append(f"  │     {al}")

        lines.append("  │")
        lines.append(f"  └{'─' * 44}")
        lines.append("")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# B. Analytics — pure SQL
# ---------------------------------------------------------------------------


def analytics(
    client: str | None = None,
    project: str | None = None,
    project_id: str | None = None,
    week: bool = False,
    month: bool = False,
    env: str | None = None,
    include_automated: bool = False,
    db_path: Path | None = None,
    price_table: _Prices | None = None,
) -> records.Analytics:
    """Run analytics queries against sessions.db.

    With a non-empty price_table (N4's `config.price_table`), the env/model
    breakdowns and the total carry estimated_cost/unpriced_models; without
    one those are None."""
    if db_path is None:
        db_path = config.get_db_path()

    conn = sql_connect(db_path)
    # Every section takes the filters; all but the two trends also take the period.
    # A project name wins over a project id. Automated sessions (N6, fixes G5) are
    # excluded by default -- scratch/plugin runs and SDK/headless invocations
    # would otherwise skew these numbers.
    filters = (
        Filters()
        .like("client", client)
        .like("project", project)
        .value("project_id", None if project else project_id)
        .env(conn, env)
        .automated(include_automated)
    )
    base = filters.copy().since(period_cutoff(7 if week else 30) if week or month else None)

    # The daily trend (sessions active in the last 14 days, bucketed by start date) and tool trends (this
    # week vs last week, by last activity) take the filters but not the period flag.
    window, this_week = filters.copy().since(period_cutoff(14)), period_cutoff(7)
    by_env, by_model = _breakdowns(conn, base, price_table)
    estimated_cost, unpriced_models = _total_cost(by_model, price_table)
    results = records.Analytics(
        period="this week" if week else "this month" if month else "all time",
        overview=records.row_as(records.Overview, _execute(conn, _OVERVIEW, base).fetchone()),
        time_per_client=tuple(records.rows_as(records.ClientTime, _execute(conn, _TIME_PER_CLIENT, base))),
        by_project=tuple(records.rows_as(records.ProjectTime, _execute(conn, _BY_PROJECT, base))),
        daily_trend=tuple(records.rows_as(records.DayTrend, _execute(conn, _DAILY_TREND, window))),
        tool_trends=tuple(records.rows_as(records.ToolTrend, _execute(conn, _TOOL_TRENDS, window, (this_week,) * 2))),
        top_tools=tuple(records.rows_as(records.ToolTotal, _execute(conn, _TOP_TOOLS, base))),
        top_topics=tuple(records.rows_as(records.TopicCount, _execute(conn, _TOP_TOPICS, base))),
        by_env=by_env,
        by_model=by_model,
        by_skill=tuple(records.rows_as(records.SkillUse, _execute(conn, _BY_SKILL, base))),
        by_mcp_server=tuple(records.rows_as(records.McpServerUse, _execute(conn, _BY_MCP_SERVER, base))),
        estimated_cost=estimated_cost,
        unpriced_models=unpriced_models,
    )

    conn.close()
    return results


# S2: an MCP tool_name is `mcp__<server>__<fn>`; the server is everything
# between `mcp__` and the next `__`. Server names carry single underscores and
# hyphens of their own (`mcp__plugin_browser-tools_playwright__browser_click`),
# so only `__` delimits. Non-MCP tools (Read, Bash, ...) are left out of this
# breakdown -- top_tools already covers them.
_MCP_SERVER = "substr(st.tool_name, 6, instr(substr(st.tool_name, 6), '__') - 1)"

# analytics()'s queries (sql/analyzer.sql); their slots hold only these fragments.
_TIME_PER_CLIENT = Template(AnalyzerSQL.time_per_client)
_OVERVIEW = Template(AnalyzerSQL.overview)
_TOP_TOOLS = Template(AnalyzerSQL.top_tools)
_TOP_TOPICS = Template(AnalyzerSQL.top_topics)
_BY_PROJECT = Template(
    AnalyzerSQL.by_project,
    fixed={"project_label": PROJECT_LABEL, "project_join": PROJECT_JOIN, "project_key": PROJECT_KEY},
)
_DAILY_TREND = Template(AnalyzerSQL.daily_trend)
_TOOL_TRENDS = Template(AnalyzerSQL.tool_trends, fixed={"last_active": LAST_ACTIVE})
_BY_ENV = Template(AnalyzerSQL.by_env)
_BY_MODEL = Template(AnalyzerSQL.by_model)
_BY_SKILL = Template(AnalyzerSQL.by_skill)
_BY_MCP_SERVER = Template(AnalyzerSQL.by_mcp_server, fixed={"mcp_server": _MCP_SERVER})


def _execute(conn: sqlite3.Connection, query: Template, f: Filters, before: tuple[str, ...] = ()) -> sqlite3.Cursor:
    params: list[object] = [*before, *f.params]
    return conn.execute(query.render(f), params)


def _breakdowns(
    conn: sqlite3.Connection, filters: Filters, price_table: _Prices | None = None
) -> tuple[tuple[records.Priced[records.EnvTime], ...], tuple[records.Priced[records.ModelTokens], ...]]:
    """S2: sessions per environment and tokens per model (from session_models,
    N4's source), under the same filters as the rest of analytics() and priced
    with a non-empty price table. Per skill and per MCP server are analytics()'s."""
    env = records.rows_as(records.EnvTime, _execute(conn, _BY_ENV, filters))
    model = records.rows_as(records.ModelTokens, _execute(conn, _BY_MODEL, filters))
    return _add_cost(conn, env, "env", filters, price_table), _add_cost(conn, model, "model", filters, price_table)


def _add_cost(
    conn: sqlite3.Connection, rows: Sequence[_Row], group: str, filters: Filters, price_table: _Prices | None
) -> tuple[records.Priced[_Row], ...]:
    """Price the env/model breakdowns through N4's own path (search.estimate_costs: per-model rates,
    longest-prefix match, unpriced models listed), so no token math is re-derived here. Cost isn't attributed
    to skills or MCP servers: a session's tokens can't be split between the several of either it used."""
    if not price_table:
        return tuple(records.Priced(row=r, estimated_cost=None, unpriced_models=None) for r in rows)
    costs, unpriced = estimate_costs(usage_per_model(conn, group, filters), price_table)
    return tuple(
        records.Priced(row=r, estimated_cost=costs.get(r.bucket), unpriced_models=unpriced.get(r.bucket, ()))
        for r in rows
    )


def _total_cost(
    by_model: Sequence[records.Priced[records.ModelTokens]], price_table: _Prices | None
) -> tuple[float | None, tuple[str, ...] | None]:
    """The models' total estimated USD and their sorted unpriced models; None and None without a price table."""
    unpriced = tuple(sorted({m for r in by_model for m in r.unpriced_models or ()}))
    return (sum((r.estimated_cost or 0.0 for r in by_model), 0.0), unpriced) if price_table else (None, None)


def format_analytics(data: records.Analytics) -> str:
    """Format analytics record as readable CLI output."""
    lines: list[str] = []

    period = data.period
    lines.append(f"\nSession analytics — {period}")
    lines.append("═" * 50)

    # Overview
    ov = data.overview
    total = ov.total_sessions
    lines.append(
        f"\n  📊 {total} sessions · {_hours(ov.total_active_minutes)}h active "
        f"({_hours(ov.total_minutes)}h wall-clock) · "
        f"avg {ov.avg_active_minutes or 0}min active/session · "
        f"avg {ov.avg_exchanges or 0} exchanges"
    )

    # Time per client
    tpc = data.time_per_client
    if tpc:
        lines.append("\n  ⏱  Time per client")
        lines.append(f"  {'─' * 46}")
        for r in tpc:
            lines.append(
                f"  {r.client:25s}  {r.sessions:>4d} sessions  {_active_wall(r, r.total_minutes, 6)}  "
                f"avg {r.avg_exchanges} exchanges"
            )

    # By project
    bp = data.by_project
    if bp:
        lines.append("\n  📁 By project")
        lines.append(f"  {'─' * 46}")
        for r in bp:
            lines.append(f"  {r.project_name:25s}  {r.sessions:>4d} sessions  {_active_wall(r, r.total_minutes, 6)}")

    lines.extend(_format_breakdowns(data))

    # Daily trend
    dt = data.daily_trend
    if dt:
        lines.append("\n  📈 Daily trend (last 14 days)")
        lines.append(f"  {'─' * 46}")
        for r in dt:
            bar = "█" * min(int((r.active_minutes or 0) / 15), 40)
            lines.append(f"  {r.day}  {r.sessions:>3d} sessions  {_active_wall(r, r.minutes, 5)}  {bar}")

    # Top tools
    tt = data.top_tools
    if tt:
        lines.append("\n  🔧 Top tools")
        lines.append(f"  {'─' * 46}")
        for r in tt:
            lines.append(f"  {r.tool_name:25s}  {r.total:>6d} uses  ({r.session_count} sessions)")

    # Tool trends
    trends = data.tool_trends
    if trends:
        lines.append("\n  📊 Tool trends (this week vs last)")
        lines.append(f"  {'─' * 46}")
        for r in trends:
            tw = r.this_week or 0
            lw = r.last_week or 0
            if lw > 0:
                pct = round((tw - lw) / lw * 100)
                arrow = "↑" if pct > 0 else ("↓" if pct < 0 else "→")
                change = f"{arrow} {abs(pct)}%"
            elif tw > 0:
                change = "NEW"
            else:
                change = ""
            lines.append(f"  {r.tool_name:25s}  {tw:>5d} (was {lw:>5d})  {change}")

    # Top topics
    topics = data.top_topics
    if topics:
        lines.append("\n  💬 Most discussed topics")
        lines.append(f"  {'─' * 46}")
        for r in topics[:10]:
            lines.append(f"  {r.mentions:>3d}×  {r.topic}")

    return "\n".join(lines)


def _hours(minutes: int | None) -> float:
    """Minutes as hours to one decimal; 0 (shown as `0`) when there are none."""
    return round(minutes / 60, 1) if minutes else 0


def _active_wall(row: _Timed, wall_minutes: int | None, width: int) -> str:
    """A row's active hours, then its wall-clock hours in parentheses, e.g. `   1.2h active (1.6h wall-clock)`."""
    return f"{(row.active_minutes or 0) / 60:>{width}.1f}h active ({(wall_minutes or 0) / 60:.1f}h wall-clock)"


def _format_section(title: str, rows: Sequence[_T], cells: _Cell[_T], cost_cell: _Cell[_T] | None = None) -> list[str]:
    """One S2 breakdown section; `cells(row)` renders a row's own columns,
    `cost_cell(row)`, when given, the trailing est_cost column."""
    if not rows:
        return []
    lines = [f"\n  {title}", f"  {'─' * 46}" + (f" {'est_cost':>10}" if cost_cell else "")]
    for r in rows:
        lines.append(cells(r) + (f" {cost_cell(r):>10}" if cost_cell else ""))
    return lines


def _format_breakdowns(data: records.Analytics) -> list[str]:
    """Render analytics()'s S2 breakdowns (env, model, skill, MCP server).
    Cost follows `sessions cost` (N4): shown only when analytics() was given
    a price table, never as zero, with `*` marking unpriced models."""
    try:
        from .cli import _env_label, _format_cost
    except ImportError:
        from cli import _env_label, _format_cost

    def cost_cell(r: records.Priced[records.EnvTime] | records.Priced[records.ModelTokens] | records.Analytics) -> str:
        return _format_cost(r.estimated_cost, r.unpriced_models)

    show_cost = data.estimated_cost is not None
    lines = [f"\n  💲 Estimated cost: {cost_cell(data)}"] if show_cost else []
    lines += _format_section(
        "🌐 By environment",
        data.by_env,
        lambda r: (
            f"  {_env_label(r.row.env or '(none)'):25s}  {r.row.sessions:>4d} sessions  "
            f"{_active_wall(r.row, r.row.total_minutes, 6)}"
        ),
        cost_cell if show_cost else None,
    )
    lines += _format_section(
        "🧠 By model",
        data.by_model,
        lambda r: f"  {r.row.model[:25]:25s}  {r.row.sessions:>4d} sessions  {r.row.total_tokens or 0:>14,} tokens",
        cost_cell if show_cost else None,
    )
    lines += _format_section(
        "🧩 By skill",
        data.by_skill,
        lambda r: f"  {r.skill_name[:25]:25s}  {r.sessions:>4d} sessions  {r.uses:>6d} uses",
    )
    lines += _format_section(
        "🔌 By MCP server",
        data.by_mcp_server,
        lambda r: f"  {r.server[:25]:25s}  {r.calls:>6d} calls  {r.tools:>3d} tools  ({r.sessions} sessions)",
    )
    if show_cost and data.unpriced_models:
        lines.append("\n  * excludes models not in price_table")
    return lines
