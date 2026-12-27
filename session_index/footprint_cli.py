"""`sessions footprint` (A3 D8, D9): `<session>`, what filled one session's context, turn by turn, and the largest
pieces of each segment between drops in context size; or `--by <group>`, pieces across sessions ranked by group.
`cli.HANDLERS` registers `cmd_footprint`."""

from __future__ import annotations

import argparse
import sqlite3
import sys

try:
    from . import config, footprint, records
    from .cli_usage import cost_since
    from .records import FootprintArgs, FootprintTotal, PieceGroup, PieceRow, SessionFootprint, TurnLine
    from .search import SessionSearch
    from .search_filters import Filters
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import config
    import footprint
    import records
    from cli_usage import cost_since
    from records import FootprintArgs, FootprintTotal, PieceGroup, PieceRow, SessionFootprint, TurnLine
    from search import SessionSearch
    from search_filters import Filters
    from sql import connect as sql_connect

NO_FOOTPRINT = "No footprint recorded for this session."
SESSION_TOP = 10  # D9: piece groups per segment
BY_TOP = 20  # D9: rows for --by
NO_TOTALS = "No footprint pieces in range."
COUNTED_ONCE = "Pieces count once, on the turn they were added, not on every turn that resends them."
NO_SHAPES = (
    "This transcript records no request shapes: the system prompt and tool definitions (and, before rendered"
    " attachments, the attachments) aren't measured, so they show as unexplained growth."
)
_TABLE = "{:>4}  {:<16}  {:>9}  {:>9}  {:>12}  {}"
_BY_TABLE = "{:<{width}}  {:>14}  {:>12}  {:>7}  {:>8}"
_BY_WIDTH = (16, 72)  # a label column's bounds: as wide as the widest label shown, within them
_GROUP_WIDTH = (40, 72)  # 72 fits `mcp_result ` and the longest MCP tool names seen live (57)
_BY_HEADING = {"kind": "Kind", "mcp": "MCP server", "tool_def": "Tool definition"}  # else the --by value, capitalized


def cmd_footprint(args: argparse.Namespace) -> None:
    a = records.args_as(records.FootprintArgs, args)
    if problem := form_error(a):
        print(f"sessions footprint: {problem}", file=sys.stderr)
        sys.exit(2)
    ratio = config.get_footprint_bytes_per_token()
    if a.by is not None:
        print("\n".join(by_lines(a, records.FootprintGrouping(a.by), ratio)))
    elif a.session is not None:
        session_form(a, a.session, ratio)


def form_error(a: FootprintArgs) -> str | None:
    """Why the command line mixes the two forms (D9), or None: exactly one of a session and --by, and each form
    only its own flags."""
    if (a.session is None) == (a.by is None):
        return "give a session id or --by, not both" if a.session is not None else "give a session id or --by"
    if a.session is not None:
        by_only = (a.week, a.month, a.days is not None, a.include_automated, a.agents)
        flags = ("--week", "--month", "--days", "--include-automated", "--agents")
        given = [flag for flag, on in zip(flags, by_only, strict=True) if on]
        return f"{given[0]} goes only with --by" if given else None
    return "--all goes only with a session id" if a.all else None


def session_form(a: FootprintArgs, session: str, ratio: float) -> None:
    """`sessions footprint <session>`."""
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        session_id = searcher.resolve_session_prefix(session)
        header = searcher.session_header(session_id) if session_id else None
        if session_id is None or header is None:  # a full-length id or child key is returned unchecked
            print(f"No indexed session matches {session!r}.", file=sys.stderr)
            sys.exit(1)
    finally:
        searcher.close()
    conn = _read_only(a)
    try:
        found = footprint.load(conn, session_id, ratio, a.top or SESSION_TOP)
    finally:
        conn.close()
    print(f"{header.title_display or '(unnamed)'} ({session_id})")
    if found is None:
        print(NO_FOOTPRINT)
        return
    print("\n".join(session_lines(found, ratio, show_all=a.all)))


def _read_only(a: FootprintArgs) -> sqlite3.Connection:
    return sql_connect(f"{a.db_path.absolute().as_uri()}?mode=ro", uri=True)  # D8: read only, never migrated


def by_lines(a: FootprintArgs, by: records.FootprintGrouping, ratio: float) -> list[str]:
    """`sessions footprint --by <group>`: the notes and the table."""
    since = cost_since(a.days, week=a.week, month=a.month)
    where = Filters().since(since).automated(a.include_automated)
    conn = _read_only(a)
    try:
        rows = footprint.totals(conn, by, where, agents=a.agents, top=a.top or BY_TOP)
    finally:
        conn.close()
    out = [f"Columns marked ~ are estimates, at {ratio:g} bytes per token.", COUNTED_ONCE, ""]
    if not rows:
        return [*out, NO_TOTALS]
    heading = _BY_HEADING.get(by.value, by.value.capitalize())
    width = fit([heading, *(_label(t) for t in rows)], _BY_WIDTH)
    out.append(_BY_TABLE.format(heading, "Bytes", "~Tokens", "Pieces", "Sessions", width=width))
    return out + [total_line(t, ratio, width) for t in rows]


def _label(t: FootprintTotal) -> str:
    return "(unnamed)" if t.label is None else t.label


def total_line(t: FootprintTotal, ratio: float, width: int) -> str:
    tokens = footprint.estimate(t.size, ratio)
    return _BY_TABLE.format(_label(t), f"{t.size:,}", f"~{tokens:,}", t.pieces, t.session_count, width=width)


def session_lines(fp: SessionFootprint, ratio: float, *, show_all: bool) -> list[str]:
    """Everything after the title line."""
    sizes = [t.context_tokens for t in fp.turns]
    drops = sum(1 for t in fp.turns if t.growth < 0)
    out = [
        f"Columns marked ~ are estimates, at {ratio:g} bytes per token; context sizes are from usage.",
        COUNTED_ONCE,
        f"Turns: {len(fp.turns)} · peak {max(sizes):,} · final {sizes[-1]:,} · compactions {drops}",
    ]
    if not fp.has_shapes:
        out.append(NO_SHAPES)
    shown = list(fp.turns) if show_all else footprint.listed(fp.turns)
    out += ["", _TABLE.format("Turn", "Time", "Context", "Growth", "~Unexplained", "Largest piece").rstrip()]
    out += [turn_line(t, ratio) for t in shown]
    if left_out := len(fp.turns) - len(shown):
        out.append(f"({left_out} turns not listed; --all lists every turn)")
    width = fit([label(g.kind, g.name) for s in fp.segments for g in s.top], _GROUP_WIDTH)
    for seg in (s for s in fp.segments if s.top):
        out += ["", f"Top pieces, turns {seg.first_turn}-{seg.last_turn}:"]
        out += [group_line(g, ratio, width) for g in seg.top]
    return out


def fit(labels: list[str], bounds: tuple[int, int]) -> int:
    """A label column's width: the widest label, within `bounds`; the lower bound when there are none."""
    low, high = bounds
    return min(high, max(low, *(len(x) for x in labels))) if labels else low


def turn_line(t: TurnLine, ratio: float) -> str:
    unexplained = "" if t.unexplained is None else f"{t.unexplained:,}"
    return _TABLE.format(
        t.turn,
        (t.ts or "")[:16].replace("T", " "),
        f"{t.context_tokens:,}",
        f"{t.growth:,}",
        unexplained,
        largest(t.largest, ratio),
    ).rstrip()


def largest(p: PieceRow | None, ratio: float) -> str:
    if p is None:
        return ""
    return f"{label(p.kind, p.name)} (~{footprint.estimate(p.size, ratio):,})"


def group_line(g: PieceGroup, ratio: float, width: int) -> str:
    pieces = "piece" if g.count == 1 else "pieces"
    tokens = footprint.estimate(g.size, ratio)
    return f"  {label(g.kind, g.name):<{width}}  {g.count:>5} {pieces:<6}  {g.size:>12,} B  ~{tokens:,}"


def label(kind: str, name: str | None) -> str:
    return f"{kind} {name}" if name else kind
