"""The context footprint's read side (A3 D7-D9): one session's turns and pieces from `session_turns` and
`session_footprint`, with growth, the estimated tokens the pieces don't explain, and the largest piece groups of
each segment; and `totals`, the pieces across sessions grouped by `--by`. Estimates are bytes over the configured
ratio, rounded once per total. Never migrates the DB."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Sequence

try:
    from . import records
    from .records import (
        FootprintGrouping,
        FootprintTotal,
        PieceGroup,
        PieceKind,
        PieceRow,
        Segment,
        SessionFootprint,
        TurnLine,
        TurnRow,
    )
    from .search_filters import OWNER_FILLS, Filters
    from .sql import FootprintSQL, Template
except ImportError:  # script mode: session_index/ itself on sys.path
    import records
    from records import (
        FootprintGrouping,
        FootprintTotal,
        PieceGroup,
        PieceKind,
        PieceRow,
        Segment,
        SessionFootprint,
        TurnLine,
        TurnRow,
    )
    from search_filters import OWNER_FILLS, Filters
    from sql import FootprintSQL, Template

LISTED_GROWTHS = 20  # D9: the turns with the largest growth listed by default, beside every drop
_SHAPE_KINDS = frozenset({PieceKind.SYSTEM.value, PieceKind.TOOL_DEF.value})

# Whitelist map (A0, A3 D8): a `--by` key -> the group expression and the rows it keeps. An MCP tool's server is the
# part of its name between `mcp__` and the next `__` (a server name holding `__` is cut short; none seen live).
_MCP_REST = "substr(fp.name, 6)"
_BY = {
    "kind": {"group_col": "fp.kind", "rows": "1=1"},
    "tool": {"group_col": "fp.name", "rows": "fp.kind IN ('tool_result', 'mcp_result')"},
    "mcp": {
        "group_col": f"CASE WHEN instr({_MCP_REST}, '__') > 0"
        f" THEN substr({_MCP_REST}, 1, instr({_MCP_REST}, '__') - 1) ELSE {_MCP_REST} END",
        "rows": "fp.kind = 'mcp_result'",  # footprint_shape names only `mcp__` tools so
    },
    **{
        kind: {"group_col": "fp.name", "rows": f"fp.kind = '{kind}'"}
        for kind in ("skill", "reminder", "hook", "tool_def")
    },
}
_BY_GROUP = Template(
    FootprintSQL.by_group,
    choices={
        f"{key}|{who}": {**parts, "owner": rows}
        for key, parts in _BY.items()
        for who, rows in OWNER_FILLS["footprint"].items()
    },
)


def estimate(size: int, ratio: float) -> int:
    """Bytes as estimated tokens, rounded once, half up (Python's `round` takes halves to even)."""
    return int(size / ratio + 0.5)  # sizes are never negative


def load(conn: sqlite3.Connection, session_id: str, ratio: float, top: int) -> SessionFootprint | None:
    """The session's footprint, or None when it has no turns (or the DB predates the footprint tables)."""
    if not conn.execute(FootprintSQL.has_footprint_table).fetchone():
        return None
    turns = records.rows_as(TurnRow, conn.execute(FootprintSQL.turns_of, (session_id,)))
    if not turns:
        return None
    pieces = records.rows_as(PieceRow, conn.execute(FootprintSQL.pieces_of, (session_id,)))
    return build(turns, pieces, ratio, top)


def build(turns: Sequence[TurnRow], pieces: Sequence[PieceRow], ratio: float, top: int) -> SessionFootprint:
    """Turn lines and segments from the rows; a turn whose context size dropped starts a segment."""
    at: defaultdict[int, list[PieceRow]] = defaultdict(list)
    for p in pieces:
        at[p.turn].append(p)
    lines: list[TurnLine] = []
    starts: list[int] = []
    previous = 0
    for t in turns:
        growth = t.context_tokens - previous
        mine = at.get(t.turn, [])
        if growth < 0 or not starts:
            starts.append(t.turn)
        lines.append(
            TurnLine(
                turn=t.turn,
                ts=t.ts,
                context_tokens=t.context_tokens,
                growth=growth,
                unexplained=None if growth < 0 else growth - estimate(sum(p.size for p in mine), ratio),
                largest=max(mine, key=lambda p: p.size, default=None),
            )
        )
        previous = t.context_tokens
    ends = [s - 1 for s in starts[1:]] + [turns[-1].turn]
    segments = tuple(
        Segment(first_turn=s, last_turn=e, top=top_groups([p for p in pieces if s <= p.turn <= e], top))
        for s, e in zip(starts, ends, strict=True)
    )
    return SessionFootprint(
        turns=tuple(lines), segments=segments, has_shapes=any(p.kind in _SHAPE_KINDS for p in pieces)
    )


def top_groups(pieces: Sequence[PieceRow], top: int) -> tuple[PieceGroup, ...]:
    """The `top` largest (kind, name) groups by total bytes; ties by kind, then name."""
    sizes: defaultdict[tuple[str, str | None], list[int]] = defaultdict(list)
    for p in pieces:
        sizes[p.kind, p.name].append(p.size)
    groups = [PieceGroup(kind=k, name=n, count=len(v), size=sum(v)) for (k, n), v in sizes.items()]
    groups.sort(key=lambda g: (-g.size, g.kind, g.name or ""))
    return tuple(groups[:top])


def listed(turns: Sequence[TurnLine]) -> list[TurnLine]:
    """The default listing (D9): the turns with the largest growth and every turn whose size dropped, in turn
    order."""
    grown = sorted((t for t in turns if t.growth >= 0), key=lambda t: (-t.growth, t.turn))[:LISTED_GROWTHS]
    keep = {t.turn for t in grown} | {t.turn for t in turns if t.growth < 0}
    return [t for t in turns if t.turn in keep]


def totals(
    conn: sqlite3.Connection, by: FootprintGrouping, where: Filters, *, agents: bool, top: int
) -> list[FootprintTotal]:
    """The `top` largest groups across the sessions `where` keeps (the window and automated filters, as
    `sessions cost` uses); with `agents`, children's pieces count as their sessions'. Empty when the DB predates
    the footprint tables."""
    if not conn.execute(FootprintSQL.has_footprint_table).fetchone():
        return []
    sql = _BY_GROUP.render(where, f"{by}|{'agents' if agents else 'own'}")
    return records.rows_as(FootprintTotal, conn.execute(sql, [*where.params, top]))
