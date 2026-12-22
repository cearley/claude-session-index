"""`sessions hooks` (A4 D6): what each hook did across sessions, and with `--name`, the sessions it ran in and the
commands that failed or blocked. `cli.HANDLERS` registers `cmd_hooks`. Reads only: it never migrates the DB."""

from __future__ import annotations

import argparse
import sqlite3
import sys

try:
    from . import records
    from .cli_usage import cost_since
    from .footprint_cli import fit
    from .records import BlockingCommand, FailingCommand, HooksArgs, HookSession, HookTotal
    from .search_filters import OWNER_FILLS, Filters, like_literal
    from .sql import HookSQL, Template
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import records
    from cli_usage import cost_since
    from footprint_cli import fit
    from records import BlockingCommand, FailingCommand, HooksArgs, HookSession, HookTotal
    from search_filters import OWNER_FILLS, Filters, like_literal
    from sql import HookSQL, Template
    from sql import connect as sql_connect

NO_HOOKS = "No hook runs recorded in range."
NOT_RECORDED = "script not recorded"
BLOCK_NOTE = (
    "Blocks are tool calls and turn ends a hook stopped; Followed counts those an interrupt or correction came right"
    " after, a sign the block misled the agent rather than proof."
)
SESSIONS_LISTED = 20
_NAME_WIDTH = (16, 32)  # MCP tool hooks have longer names, which push their own row out
_COLUMNS = ("Runs", "Context", "Messages", "Blocks", "Followed", "Errors", "Cancelled", "Stopped", "Sessions")
_WHO = ("own", "agents")
_BOTH = {who: {t: OWNER_FILLS[t][who] for t in ("hooks", "guardrails")} for who in _WHO}
_BY_NAME = Template(HookSQL.by_name, choices=_BOTH)
_BY_SESSION = Template(HookSQL.by_session, choices=_BOTH)
_FAILING = Template(HookSQL.failing_commands, choices={who: {"hooks": OWNER_FILLS["hooks"][who]} for who in _WHO})
_BLOCKING = Template(
    HookSQL.blocking_commands, choices={who: {"guardrails": OWNER_FILLS["guardrails"][who]} for who in _WHO}
)


def cmd_hooks(args: argparse.Namespace) -> None:
    a = records.args_as(records.HooksArgs, args)
    if a.top is not None and a.name is None:
        print("sessions hooks: --top goes only with --name", file=sys.stderr)
        sys.exit(2)
    conn = sql_connect(f"{a.db_path.absolute().as_uri()}?mode=ro", uri=True)
    try:
        print("\n".join(lines(conn, a)))
    finally:
        conn.close()


def lines(conn: sqlite3.Connection, a: HooksArgs) -> list[str]:
    """The whole report."""
    if not conn.execute(HookSQL.has_hook_tables).fetchone():
        return [NO_HOOKS]
    where = Filters().since(cost_since(a.days, week=a.week, month=a.month)).automated(a.include_automated)
    who = "agents" if a.agents else "own"
    pattern = None if a.name is None else f"{like_literal(a.name)}:%"
    params = [a.name, a.name, pattern, *where.params]
    totals = records.rows_as(HookTotal, conn.execute(_BY_NAME.render(where, who), params))
    if not totals:
        return [NO_HOOKS]
    out = [BLOCK_NOTE, "", *total_lines(totals)]
    if a.name is None:
        return out
    sessions = records.rows_as(HookSession, conn.execute(_BY_SESSION.render(where, who), params))
    failing = records.rows_as(FailingCommand, conn.execute(_FAILING.render(where, who), params))
    blocking = records.rows_as(BlockingCommand, conn.execute(_BLOCKING.render(where, who), params))
    return [
        *out,
        *session_lines(sessions, a.top or SESSIONS_LISTED),
        *blocking_lines(blocking),
        *failing_lines(failing),
    ]


def total_lines(totals: list[HookTotal]) -> list[str]:
    width = fit(["Hook", *(t.hook_name for t in totals)], _NAME_WIDTH)
    out = [f"{'Hook':<{width}}" + "".join(f"  {c:>9}" for c in _COLUMNS)]
    for t in totals:
        counts = (
            t.runs,
            t.contexts,
            t.messages,
            t.blocks,
            t.followed,
            t.errors,
            t.cancelled,
            t.stopped,
            t.session_count,
        )
        out.append(f"{t.hook_name:<{width}}" + "".join(f"  {n:>9,}" for n in counts))
    return out


def session_lines(sessions: list[HookSession], top: int) -> list[str]:
    out = ["", "Sessions, newest first:"]
    out += [
        f"  {s.session_id[:8]}  {(s.start_time or '')[:10]:<10}  {s.runs:>7,} runs  {s.blocks:>4,} blocks"
        f"  {s.errors:>4,} errors  {s.title_display or '(unnamed)'}"
        for s in sessions[:top]
    ]
    more = len(sessions) - top
    return [*out, f"  ({more} more not listed; --top N lists more)"] if more > 0 else out


def blocking_lines(blocking: list[BlockingCommand]) -> list[str]:
    if not blocking:
        return []
    return [
        "",
        "Commands that blocked:",
        *(f"  {b.count:>5,}  {one_line(b.command) or NOT_RECORDED}" for b in blocking),
    ]


def failing_lines(failing: list[FailingCommand]) -> list[str]:
    """Each command that errored or was cancelled, and under it the first line of its last message."""
    if not failing:
        return []
    out = ["", "Commands that failed:"]
    for f in failing:
        out.append(f"  {f.count:>5,}  {f.outcome:<9}  {one_line(f.command) or NOT_RECORDED}")
        if f.message:
            out.append(f"         {first_line(f.message)}")
    return out


def one_line(command: str | None) -> str:
    return " ".join((command or "").split())


def first_line(message: str) -> str:
    return next((line.strip() for line in message.splitlines() if line.strip()), "")
