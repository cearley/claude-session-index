"""`sessions postmortem <session>` (A4 D7): prints `postmortem.load`'s page, one function per section.
`cli.HANDLERS` registers `cmd_postmortem`."""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Callable

try:
    from . import config, footprint, hook_shape, postmortem, records
    from .footprint_cli import NO_FOOTPRINT, NO_SHAPES, label
    from .postmortem import first_line
    from .records import ChildLine, GuardrailKind, HitRow, HookOutcome, Postmortem, RepeatedProblem
    from .resume import env_label
    from .search import SessionSearch
    from .sql import HookSQL
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    import config
    import footprint
    import hook_shape
    import postmortem
    import records
    from footprint_cli import NO_FOOTPRINT, NO_SHAPES, label
    from postmortem import first_line
    from records import ChildLine, GuardrailKind, HitRow, HookOutcome, Postmortem, RepeatedProblem
    from resume import env_label
    from search import SessionSearch
    from sql import HookSQL
    from sql import connect as sql_connect

HOOKS_PARSER_VERSION = 19  # the first that records hook runs and guardrail hits
DECISIONS_SINCE = (2, 1, 322)  # the first Claude Code version that records permission decisions
NEEDS_INDEX = "This index has no hook activity yet: run `sessions index` first."
STALE = (
    "Indexed before hook activity was recorded. `sessions index` adds it, if the transcript or its archive copy still"
    " exists."
)
TEXT_ONLY = (
    "This Claude Code version doesn't record permission decisions: denials are recognized by their result text only."
)
NO_EVENTS = "Not recorded: this session was last indexed before the event log existed."
MESSAGE_SHOWN = 100
_NONE = ["  none"]


def cmd_postmortem(args: argparse.Namespace) -> None:
    a = records.args_as(records.PostmortemArgs, args)
    searcher = SessionSearch(db_path=a.db_path)
    searcher.connect()
    try:
        session_id = searcher.resolve_session_prefix(a.session)
    finally:
        searcher.close()
    conn = sql_connect(f"{a.db_path.absolute().as_uri()}?mode=ro", uri=True)
    try:
        if not conn.execute(HookSQL.has_hook_tables).fetchone():
            print(NEEDS_INDEX, file=sys.stderr)
            sys.exit(1)
        found = postmortem.load(conn, session_id) if session_id else None
    finally:
        conn.close()
    if found is None:  # no match, or a full-length id or child key, which the resolver returns unchecked
        print(f"No indexed session matches {a.session!r}.", file=sys.stderr)
        sys.exit(1)
    print("\n".join(page(found, config.get_footprint_bytes_per_token())))


def page(p: Postmortem, ratio: float) -> list[str]:
    """The header and every section, in order."""
    sections: tuple[tuple[str, Callable[[], list[str]]], ...] = (
        ("Skills", lambda: skills(p)),
        ("MCP", lambda: mcp(p)),
        ("Hooks", lambda: hooks(p)),
        ("Guardrails", lambda: guardrails(p)),
        ("Friction", lambda: friction(p)),
        ("Footprint", lambda: context(p, ratio)),
        ("Compactions", lambda: compactions(p)),
        ("Subagents", lambda: subagents(p)),
    )
    out = header(p)
    for title, body in sections:
        out += ["", title, *body()]
    return out


def clock(ts: str | None) -> str:
    return (ts or "")[:16].replace("T", " ") or "no time"


def many(n: int, noun: str) -> str:
    """`1 call`, `2 calls`; a noun phrase takes its plural at the end."""
    plural = f"{noun[:-1]}ies" if noun.endswith("dy") else f"{noun}s"
    return f"{n:,} {noun if n == 1 else plural}"


def _words(text: str | None) -> str:
    return " ".join((text or "").split())


def header(p: Postmortem) -> list[str]:
    s = p.session
    facts = [
        s.project_name or "(no project)",
        env_label(s.source_env) if s.source_env else "",
        clock(s.start_time),
        f"{s.active_minutes or 0}m active",
        f"Claude Code {s.cc_version}" if s.cc_version else "",
    ]
    return [f"{s.title_display or '(unnamed)'} ({s.session_id})", " · ".join(f for f in facts if f)]


def _stale(p: Postmortem) -> bool:
    return (p.session.parser_version or 0) < HOOKS_PARSER_VERSION


def _no_log(p: Postmortem) -> bool:
    """Whether the session predates the event log; one parsed since can have an empty log."""
    return _stale(p) and not p.has_events


def skills(p: Postmortem) -> list[str]:
    if _no_log(p):
        return [f"  {NO_EVENTS}"]
    out = [
        f"  {clock(s.first_ts)}  {s.name}  ×{s.uses}" + (f"  {s.size:,} B" if s.size is not None else "")
        for s in p.skills
    ] or _NONE
    unnamed = p.unnamed_skills
    if unnamed is None:
        return out
    return [*out, f"  ({many(unnamed.count, 'skill body')}, {unnamed.size:,} B, not named in the transcript)"]


def mcp(p: Postmortem) -> list[str]:
    if _no_log(p):
        return [f"  {NO_EVENTS}"]
    out: list[str] = []
    for m in p.mcp:
        tools = ", ".join(f"{name} ×{count}" for name, count in m.tools)
        out.append(f"  {m.server}  {many(m.calls, 'call')}, {m.failed:,} failed: {tools}")
    return out or _NONE


def hooks(p: Postmortem) -> list[str]:
    if _stale(p):
        return [f"  {STALE}"]
    names = dict.fromkeys(h.hook_name for h in p.hooks)
    order = list(HookOutcome)
    out: list[str] = []
    for name in names:
        mine = {h.outcome: h.count for h in p.hooks if h.hook_name == name}
        out.append(f"  {name}  " + ", ".join(f"{mine[o.value]:,} {o}" for o in order if o.value in mine))
    if p.hook_bytes:
        added = ", ".join(f"{g.name or '?'} {g.size:,} B" for g in p.hook_bytes)
        out.append(f"  Added to the session's context: {added}")
    if p.problems:
        out += ["  Blocks, errors and cancellations:", *(problem_line(r) for r in p.problems)]
    return out or _NONE


def problem_line(r: RepeatedProblem) -> str:
    times = f" ×{r.count}" if r.count > 1 else ""
    detail = " · ".join(x for x in (_words(r.first.command), first_line(r.first.message)) if x)
    return f"    {clock(r.first.ts)}  {r.first.hook_name} {r.first.outcome}{times}" + (f"  {detail}" if detail else "")


def _before_decisions(cc_version: str | None) -> bool:
    numbers = tuple(int(n) for n in re.findall(r"\d+", cc_version or "")[:3])
    return bool(numbers) and numbers < DECISIONS_SINCE


def guardrails(p: Postmortem) -> list[str]:
    if _stale(p):
        return [f"  {STALE}"]
    out = [f"  {TEXT_ONLY}"] if _before_decisions(p.session.cc_version) else []
    out += [hit_line(h, p.session.session_id) for h in p.hits] or _NONE
    if p.hits:
        blocks = sum(1 for h in p.hits if h.kind == GuardrailKind.HOOK_BLOCK.value)
        sources = Counter(h.source or "?" for h in p.hits if h.kind == GuardrailKind.DENIED.value)
        counts = [many(blocks, "hook block")] if blocks else []
        counts += [f"{n} denied by {source}" for source, n in sorted(sources.items(), key=lambda s: (-s[1], s[0]))]
        out.append(f"  Total: {', '.join(counts)}")
    if p.other_failures:
        out.append("  Other failed results: " + ", ".join(f"{tool} ×{n}" for tool, n in p.other_failures))
    if p.answers:
        out.append(
            f"  Not failures: {many(p.answers, 'answer')} to questions, which the transcript marks as failed results"
        )
    return out


def hit_line(h: HitRow, session_id: str) -> str:
    if h.kind == GuardrailKind.HOOK_BLOCK.value:
        what = f"blocked by {h.hook_name}" + (f" [{_words(h.command)}]" if h.command else "")
    else:
        what = f"denied by {h.source}"
    who = "" if h.owner == session_id else f" (subagent {h.owner.rpartition('/')[2]})"
    after = f" → {h.followed_by}" if h.followed_by else ""
    reason = _words(hook_shape.block_reason(h.message or ""))[:MESSAGE_SHOWN]
    return f"  {clock(h.ts)}  {h.tool or 'end of turn'} {what}{who}{after}: {reason}"


def friction(p: Postmortem) -> list[str]:
    s = p.session
    counts = (
        (s.interrupts, "interrupt"),
        (s.tool_errors, "tool error"),
        (s.ask_user_questions, "question"),
        (s.corrections, "correction"),
    )
    if all(n is None for n, _ in counts):
        return ["  not measured"]
    return ["  " + ", ".join(many(n or 0, noun) for n, noun in counts)]


def context(p: Postmortem, ratio: float) -> list[str]:
    f = p.footprint
    if f is None:
        return [f"  {NO_FOOTPRINT}"]
    out = [f"  {f.last:,} tokens at the last of {many(f.turns, 'turn')}, peak {f.peak:,} at turn {f.peak_turn:,}"]
    for g in f.top:
        tokens = footprint.estimate(g.size, ratio)
        out.append(f"  {label(g.kind, g.name)}  {g.size:,} B, ~{tokens:,} tokens in {g.count:,}")
    return out if f.has_shapes else [*out, f"  {NO_SHAPES}"]


def compactions(p: Postmortem) -> list[str]:
    if _no_log(p):
        return [f"  {NO_EVENTS}"]
    out: list[str] = []
    for c in p.compactions:
        before = "no earlier turn" if c.before is None else f"{c.before:,}"
        after = "no later turn" if c.after is None else f"{c.after:,}"
        sizes = "" if c.before is None and c.after is None else f"  {before} → {after} (tokens)"
        out.append(f"  {clock(c.ts)}  {c.trigger or 'unknown trigger'}{sizes}")
    return out or _NONE


def subagents(p: Postmortem) -> list[str]:
    if not p.children:
        return _NONE
    stale = _stale(p)
    return [*([f"  {STALE}"] if stale else []), *(subagent_line(c, stale=stale) for c in p.children)]


def subagent_line(line: ChildLine, *, stale: bool) -> str:
    """A subagent and its counts that aren't zero; in a stale session only those recorded before hook activity was."""
    c, n = line.child, line.counts
    counts = (
        (0 if stale else n.hook_runs, "hook run"),
        (0 if stale else n.hits, "guardrail hit"),
        (0 if stale else n.other_failures, "other failure"),
        (n.interrupts, "interrupt"),
        (n.tool_errors, "tool error"),
    )
    shown = ", ".join(many(count, noun) for count, noun in counts if count)
    task = _words(c.description or c.prompt)[:MESSAGE_SHOWN]
    return "  " * (line.depth + 1) + f"{c.agent_type or '?'} {c.agent_id}: {task}" + (f" · {shown}" if shown else "")
