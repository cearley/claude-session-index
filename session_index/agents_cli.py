"""`sessions agents <session>` (A2 D9): one session's subagent transcripts as a tree, nested under the agent that
started each, in order of first entry. `cli.HANDLERS` registers `cmd_agents`."""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict

try:
    from . import records
    from .records import AgentEnd, ChildRow
    from .search import SessionSearch
    from .sql import SubagentSQL
except ImportError:
    import records
    from records import AgentEnd, ChildRow
    from search import SessionSearch
    from sql import SubagentSQL

NO_CHILDREN = "No subagents indexed for this session."
_ENDINGS = {AgentEnd.NOT_OBSERVED.value: "completion not observed"}


def cmd_agents(args: argparse.Namespace) -> None:
    a = records.args_as(records.AgentsArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        session_id = searcher.resolve_session_prefix(a.session)
        header = searcher.session_header(session_id) if session_id else None
        if session_id is None or header is None:  # a full-length id or child key is returned unchecked
            print(f"No indexed session matches {a.session!r}.", file=sys.stderr)
            sys.exit(1)
        indexed = searcher.db.execute(SubagentSQL.has_subagent_table).fetchone()  # none before schema step 17
        children = (
            records.rows_as(ChildRow, searcher.db.execute(SubagentSQL.children_of, (session_id,))) if indexed else []
        )
    finally:
        searcher.close()
    print(f"{header.title_display or '(unnamed)'} ({session_id})")
    if not children:
        print(NO_CHILDREN)
        return
    for depth, child in tree(children):
        print("  " * (depth + 1) + child_line(child))


def tree(children: list[ChildRow]) -> list[tuple[int, ChildRow]]:
    """The children depth first, each under its starter; one whose starter isn't indexed is top level. The input
    order (start time, then agent id) is kept among siblings."""
    known = {c.agent_id for c in children}
    under: defaultdict[str | None, list[ChildRow]] = defaultdict(list)
    for c in children:
        starter = c.parent_agent_id if c.parent_agent_id in known and c.parent_agent_id != c.agent_id else None
        under[starter].append(c)
    out: list[tuple[int, ChildRow]] = []
    printed: set[str] = set()
    for root in [*under.pop(None, []), *children]:  # children left after the roots are in a cycle: top level
        if root.agent_id in printed:
            continue
        stack = [(0, root)]
        while stack:
            depth, c = stack.pop()
            printed.add(c.agent_id)
            out.append((depth, c))
            stack.extend((depth + 1, k) for k in reversed(under.pop(c.agent_id, [])) if k.agent_id not in printed)
    return out


def child_line(c: ChildRow) -> str:
    kind = c.agent_type or "?"
    if c.team_name:
        kind += f" [team {c.team_name}]"
    return " · ".join(
        [
            kind,
            " ".join((c.description or c.prompt or "").split()),  # one line, whatever the prompt holds
            f"{c.tool_calls} tools",
            f"{c.active_minutes}m",
            f"{tokens(c.tokens)} tokens",
            _ENDINGS.get(c.ended, c.ended),  # a value a later version adds prints as stored
        ]
    )


def tokens(n: int) -> str:
    """41.2k for 41,200; whole under 1,000; M from what would round to 1000.0k."""
    if n < 1000:  # noqa: PLR2004
        return str(n)
    if round(n / 1000, 1) < 1000:  # noqa: PLR2004
        return f"{n / 1000:.1f}k"
    return f"{n / 1_000_000:.1f}M"
