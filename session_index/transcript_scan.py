"""The read-and-scan step every transcript parse shares, a session's or a subagent's (A2 D3, moved out of
`SessionIndexer._parse_session`): the file's JSON lines, `parsing.scan_transcript`'s facts, and the per-session-table
rows (`records.Snapshots`) built from them, format observations included.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path

try:
    from . import config, footprint_shape, format_shape, hook_shape, parsing
    from .records import Snapshots, TranscriptFacts
except ImportError:
    import config
    import footprint_shape
    import format_shape
    import hook_shape
    import parsing
    from records import Snapshots, TranscriptFacts

USER_TEXT_CAP = 100_000  # characters of user prompts kept for search
USER_PROMPTS_KEPT = 50


def read_entries(path: Path, label: str) -> list[dict[str, object]] | None:
    """The transcript's JSON lines, skipping lines that aren't valid JSON; None (with one stderr line naming
    `label`) when the file can't be read. A missing or unreadable file is this function's problem; anything wrong
    with the entries is the scan's."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()
    except OSError as e:
        print(f"Error parsing {label}: {e}", file=sys.stderr)
        return None
    entries: list[dict[str, object]] = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def scan(
    entries: list[dict[str, object]], correction_patterns: Sequence[str], label: str
) -> tuple[TranscriptFacts, Snapshots]:
    """`scan_transcript`'s facts for `entries`, and the snapshot rows built from them. A bug in the scan propagates,
    so it surfaces as a test failure instead of silently dropping the file from the index. `label` names the
    transcript in a warning. `facts.events` still has blocked and denied results as `error` events, which the friction
    counts are made from; the snapshot's events have them relabelled (A4 D2)."""
    facts = parsing.scan_transcript(entries, config.get_idle_gap_minutes(), list(correction_patterns))

    # User prompts, truncated to avoid huge entries.
    fts_content = "\n".join(facts.user_prompts[:USER_PROMPTS_KEPT])[:USER_TEXT_CAP]

    # Claude's reply text, excluding tool_use blocks (N1, fixes G1/serves UC1). Unlike user prompts above,
    # truncation keeps the *end*: the most recent exchanges matter more than the start of a long session.
    assistant_cap = config.get_assistant_text_cap()
    fts_assistant_content = "\n".join(facts.assistant_texts)
    if len(fts_assistant_content) > assistant_cap:
        fts_assistant_content = fts_assistant_content[-assistant_cap:]

    guardrails = hook_shape.guardrails(entries, correction_patterns)
    relabelled = hook_shape.relabel(facts.events, guardrails)
    if relabelled is None:
        print(f"Hook blocks not matched to events in {label}; they stay `error` events", file=sys.stderr)
    events, hits = relabelled or (facts.events, guardrails.hits)

    snapshots = Snapshots(
        tools=facts.tools,
        agents=facts.agents,
        skills=facts.skills,
        models=facts.models,
        fts_content=fts_content,
        fts_assistant_content=fts_assistant_content,
        # Compaction summaries, full text (not the 120-char topic preview).
        fts_summary_content="\n".join(facts.summaries),
        files=facts.files,
        events=events,
        activity_by_day=facts.activity_by_day,
        sightings=format_shape.observe(entries, facts.cc_version, facts.start_time),
        footprint=footprint_shape.measure(entries),
        hooks=hook_shape.runs(entries),
        guardrails=hits,
    )
    return facts, snapshots
