"""One session's post-mortem (A4 D7): what its skills, MCP servers, hooks and permission checks did, with its friction,
context footprint and compactions, built from the index's rows for the session and its subagents. Never migrates the
DB; `postmortem_cli.py` prints it."""

from __future__ import annotations

import sqlite3
from collections import Counter
from collections.abc import Iterable, Sequence

try:
    from . import footprint, records
    from .agents_cli import tree
    from .records import (
        API_ERROR_NAME,
        ChildCounts,
        ChildLine,
        ChildRow,
        Compaction,
        EventKind,
        EventRow,
        FootprintHighlights,
        HitRow,
        HookCount,
        HookProblem,
        McpUse,
        PieceKind,
        PieceRow,
        Postmortem,
        PostmortemSession,
        RepeatedProblem,
        SkillLoad,
        TurnRow,
    )
    from .sql import FootprintSQL, PostmortemSQL, SubagentSQL
except ImportError:  # script mode: session_index/ itself on sys.path
    import footprint
    import records
    from agents_cli import tree
    from records import (
        API_ERROR_NAME,
        ChildCounts,
        ChildLine,
        ChildRow,
        Compaction,
        EventKind,
        EventRow,
        FootprintHighlights,
        HitRow,
        HookCount,
        HookProblem,
        McpUse,
        PieceKind,
        PieceRow,
        Postmortem,
        PostmortemSession,
        RepeatedProblem,
        SkillLoad,
        TurnRow,
    )
    from sql import FootprintSQL, PostmortemSQL, SubagentSQL

TOP_GROUPS = 3
ANSWER = "answer"  # PostmortemSQL.events' kind for a user's answer to a question
_MCP_PREFIX = "mcp__"
_SHAPE_KINDS = (PieceKind.SYSTEM.value, PieceKind.TOOL_DEF.value)


def load(conn: sqlite3.Connection, session_id: str) -> Postmortem | None:
    """The session's post-mortem, or None when `session_id` isn't a `sessions` row. The DB must be at schema step 19."""
    row = conn.execute(PostmortemSQL.session, (session_id,)).fetchone()
    if row is None:
        return None
    both = (session_id, session_id)
    events = records.rows_as(EventRow, conn.execute(PostmortemSQL.events, both))
    hits = records.rows_as(HitRow, conn.execute(PostmortemSQL.hits, both))
    turns = records.rows_as(TurnRow, conn.execute(FootprintSQL.turns_of, (session_id,)))
    pieces = records.rows_as(PieceRow, conn.execute(FootprintSQL.pieces_of, (session_id,)))
    hook_pieces = [p for p in pieces if p.kind == PieceKind.HOOK.value]
    return Postmortem(
        session=records.row_as(PostmortemSession, row),
        has_events=conn.execute(PostmortemSQL.has_events, (session_id,)).fetchone() is not None,
        skills=skill_loads(events, pieces),
        unnamed_skills=next(
            iter(footprint.top_groups([p for p in pieces if p.kind == PieceKind.SKILL.value and not p.name], 1)), None
        ),
        mcp=mcp_use(events, hits),
        hooks=tuple(records.rows_as(HookCount, conn.execute(PostmortemSQL.hook_counts, both))),
        hook_bytes=footprint.top_groups(hook_pieces, len(hook_pieces)),
        problems=repeated(records.rows_as(HookProblem, conn.execute(PostmortemSQL.hook_problems, both))),
        hits=tuple(hits),
        other_failures=by_count(e.name or "?" for e in events if _failed(e)),
        answers=sum(1 for e in events if e.kind == ANSWER),
        footprint=highlights(turns, pieces),
        compactions=compactions([e for e in events if e.owner == session_id], turns),
        children=_children(conn, session_id),
    )


def _failed(e: EventRow) -> bool:
    """A failed tool result that is no guardrail hit or question's answer."""
    return e.kind == EventKind.ERROR.value and e.name != API_ERROR_NAME


def by_count(names: Iterable[str]) -> tuple[tuple[str, int], ...]:
    """Each name with its count, most first, then by name."""
    return tuple(sorted(Counter(names).items(), key=lambda item: (-item[1], item[0])))


def skill_loads(events: Sequence[EventRow], pieces: Sequence[PieceRow]) -> tuple[SkillLoad, ...]:
    """The skills and slash commands used, in order of first use."""
    used = [e for e in events if e.kind in (EventKind.SKILL.value, EventKind.SLASH.value) and e.name]
    uses = Counter(e.name or "" for e in used)
    first: dict[str, str | None] = {}
    for e in used:
        first.setdefault(e.name or "", e.ts)
    sizes: Counter[str] = Counter()
    for p in pieces:
        if p.kind == PieceKind.SKILL.value and p.name:
            sizes[p.name.lstrip("/")] += p.size
    return tuple(
        SkillLoad(name=name, uses=uses[name], first_ts=ts, size=sizes.pop(name.lstrip("/"), None))
        for name, ts in first.items()
    )


def mcp_server(tool: str) -> str:
    """An `mcp__<server>__<tool>` name's server, as `sessions footprint --by mcp` groups it."""
    return tool.removeprefix(_MCP_PREFIX).partition("__")[0]


def mcp_use(events: Sequence[EventRow], hits: Sequence[HitRow]) -> tuple[McpUse, ...]:
    """Each MCP server's calls and failures, most called first. A blocked or denied call failed too."""
    calls = Counter(
        e.name for e in events if e.kind == EventKind.TOOL.value and e.name and e.name.startswith(_MCP_PREFIX)
    )
    failures = [e.name for e in events if _failed(e)] + [h.tool for h in hits]
    failed = Counter(mcp_server(name) for name in failures if name and name.startswith(_MCP_PREFIX))
    servers: dict[str, list[tuple[str, int]]] = {}
    for name, count in calls.items():
        server = mcp_server(name)
        servers.setdefault(server, []).append((name.removeprefix(f"{_MCP_PREFIX}{server}__"), count))
    found = [
        McpUse(
            server=server,
            calls=sum(count for _, count in tools),
            failed=failed[server],
            tools=tuple(sorted(tools, key=lambda t: (-t[1], t[0]))),
        )
        for server, tools in servers.items()
    ]
    return tuple(sorted(found, key=lambda m: (-m.calls, m.server)))


def first_line(message: str | None) -> str:
    """The first non-blank line of a message, as one run of words."""
    return next((" ".join(line.split()) for line in (message or "").splitlines() if line.strip()), "")


def repeated(problems: Sequence[HookProblem]) -> tuple[RepeatedProblem, ...]:
    """The same problem once, at its first time, with how often it came up."""
    groups: dict[tuple[str, str, str | None, str], list[HookProblem]] = {}
    for p in problems:
        groups.setdefault((p.hook_name, p.outcome, p.command, first_line(p.message)), []).append(p)
    return tuple(RepeatedProblem(first=same[0], count=len(same)) for same in groups.values())


def highlights(turns: Sequence[TurnRow], pieces: Sequence[PieceRow]) -> FootprintHighlights | None:
    """The context's last and peak size and largest pieces, or None when no turns are recorded."""
    if not turns:
        return None
    peak = max(turns, key=lambda t: t.context_tokens)
    return FootprintHighlights(
        turns=len(turns),
        last=turns[-1].context_tokens,
        peak=peak.context_tokens,
        peak_turn=peak.turn,
        top=footprint.top_groups(pieces, TOP_GROUPS),
        has_shapes=any(p.kind in _SHAPE_KINDS for p in pieces),
    )


def compactions(events: Sequence[EventRow], turns: Sequence[TurnRow]) -> tuple[Compaction, ...]:
    """Each compaction of the session, with the size of the last turn before it and the first after."""
    timed = [(t.ts, t.context_tokens) for t in turns if t.ts]
    found: list[Compaction] = []
    for e in (e for e in events if e.kind == EventKind.COMPACT.value):
        before = [size for ts, size in timed if e.ts and ts <= e.ts]
        after = [size for ts, size in timed if e.ts and ts > e.ts]
        found.append(
            Compaction(
                ts=e.ts, trigger=e.name, before=before[-1] if before else None, after=after[0] if after else None
            )
        )
    return tuple(found)


def _children(conn: sqlite3.Connection, session_id: str) -> tuple[ChildLine, ...]:
    rows = records.rows_as(ChildRow, conn.execute(SubagentSQL.children_of, (session_id,)))
    found = records.rows_as(ChildCounts, conn.execute(PostmortemSQL.child_counts, (session_id,)))
    counts = {c.agent_id: c for c in found}
    return tuple(ChildLine(depth=depth, child=c, counts=counts[c.agent_id]) for depth, c in tree(rows))
