"""`sessions footprint <session>` (A3 D8, D9): what filled one session's context, turn by turn, and the largest
pieces of each segment between drops in context size. `cli.HANDLERS` registers `cmd_footprint`."""

from __future__ import annotations

import argparse
import sys

try:
    from . import config, footprint, records
    from .records import PieceGroup, PieceRow, SessionFootprint, TurnLine
    from .search import SessionSearch
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import config
    import footprint
    import records
    from records import PieceGroup, PieceRow, SessionFootprint, TurnLine
    from search import SessionSearch
    from sql import connect as sql_connect

NO_FOOTPRINT = "No footprint recorded for this session."
SESSION_TOP = 10  # D9: piece groups per segment
COUNTED_ONCE = "Pieces count once, on the turn they were added, not on every turn that resends them."
NO_SHAPES = (
    "This transcript records no request shapes: the system prompt and tool definitions (and, before rendered"
    " attachments, the attachments) aren't measured, so they show as unexplained growth."
)
_TABLE = "{:>4}  {:<16}  {:>9}  {:>9}  {:>12}  {}"


def cmd_footprint(args: argparse.Namespace) -> None:
    a = records.args_as(records.FootprintArgs, args)
    if a.session is None:
        print("sessions footprint: give a session id", file=sys.stderr)
        sys.exit(2)
    ratio = config.get_footprint_bytes_per_token()
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        session_id = searcher.resolve_session_prefix(a.session)
        header = searcher.session_header(session_id) if session_id else None
        if session_id is None or header is None:  # a full-length id or child key is returned unchecked
            print(f"No indexed session matches {a.session!r}.", file=sys.stderr)
            sys.exit(1)
    finally:
        searcher.close()
    conn = sql_connect(f"{a.db_path.absolute().as_uri()}?mode=ro", uri=True)  # D8: read only, never migrated
    try:
        found = footprint.load(conn, session_id, ratio, a.top or SESSION_TOP)
    finally:
        conn.close()
    print(f"{header.title_display or '(unnamed)'} ({session_id})")
    if found is None:
        print(NO_FOOTPRINT)
        return
    print("\n".join(session_lines(found, ratio, show_all=a.all)))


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
    for seg in (s for s in fp.segments if s.top):
        out += ["", f"Top pieces, turns {seg.first_turn}-{seg.last_turn}:"]
        out += [group_line(g, ratio) for g in seg.top]
    return out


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


def group_line(g: PieceGroup, ratio: float) -> str:
    pieces = "piece" if g.count == 1 else "pieces"
    tokens = footprint.estimate(g.size, ratio)
    return f"  {label(g.kind, g.name):<40}  {g.count:>5} {pieces:<6}  {g.size:>12,} B  ~{tokens:,}"


def label(kind: str, name: str | None) -> str:
    return f"{kind} {name}" if name else kind
