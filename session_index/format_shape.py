"""The transcript's format, as values (A5 D1, D2): which entry types, subtypes, content-block types and field
names one session's entries hold, keyed by the Claude Code version each was seen in.

Part of the parsing boundary with `parsing.py` (DOMAIN.md invariant 4): pure, entries in and sightings out, no
DB, config or filesystem. It imports only `records` and the stdlib. `scan_transcript` doesn't call it; the
indexer does, on the same entries, so the parse and the observation can't disagree about what was read.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import cast

try:
    from .records import FormatKind, FormatSighting
except ImportError:
    from records import FormatKind, FormatSighting

MISSING = "(missing)"  # the value for a `type` (or block type) that isn't a non-empty string, "" included
MAX_VALUE_CHARS = 120
MAX_SIGHTINGS = 2000  # distinct (kind, value, version) per transcript; a guard against data-shaped keys

_Key = tuple[FormatKind, str, str | None]


@dataclass(slots=True)
class _Span:
    """The earliest and latest time one value was seen at; mutable while one transcript is read."""

    first: str | None
    last: str | None

    def widen(self, ts: str | None) -> None:
        if ts is None:
            return
        if self.first is None or ts < self.first:
            self.first = ts
        if self.last is None or ts > self.last:
            self.last = ts


def _text(value: object) -> str | None:
    """A non-empty string, else None (the parser's own `if version:` test)."""
    return value if isinstance(value, str) and value else None


def _object(value: object) -> dict[str, object] | None:
    """A JSON object, else None. Its keys are strings: JSON allows nothing else."""
    return cast("dict[str, object]", value) if isinstance(value, dict) else None


def _keys(prefix: str, obj: dict[str, object] | None) -> Iterator[tuple[FormatKind, str]]:
    for key in obj or {}:
        yield FormatKind.FIELD, f"{prefix}.{key}"


def _blocks(entry_type: str, message: dict[str, object] | None) -> Iterator[tuple[FormatKind, str]]:
    content = message.get("content") if message else None
    if not isinstance(content, list):
        return
    for block in cast("list[object]", content):
        block_obj = _object(block)
        if block_obj is not None:
            yield FormatKind.BLOCK, f"{entry_type}:{_text(block_obj.get('type')) or MISSING}"


def _subtypes(entry_type: str, entry: dict[str, object]) -> Iterator[tuple[FormatKind, str]]:
    subtype = _text(entry.get("subtype"))
    if subtype:
        yield FormatKind.SUBTYPE, f"{entry_type}/{subtype}"
    attachment = _object(entry.get("attachment")) if entry_type == "attachment" else None
    attachment_type = _text(attachment.get("type")) if attachment else None
    if attachment_type:
        yield FormatKind.SUBTYPE, f"{entry_type}/{attachment_type}"


def _entry_values(entry: dict[str, object]) -> Iterator[tuple[FormatKind, str]]:
    """Every format value one entry holds (D1's table)."""
    entry_type = _text(entry.get("type")) or MISSING
    message = _object(entry.get("message"))
    yield FormatKind.TYPE, entry_type
    yield from _subtypes(entry_type, entry)
    yield from _blocks(entry_type, message)
    yield from _keys(entry_type, entry)
    yield from _keys(f"{entry_type}.message", message)
    yield from _keys(f"{entry_type}.message.usage", _object(message.get("usage")) if message else None)


def _tally(spans: dict[_Key, _Span], entry: dict[str, object], version: str | None, ts: str | None) -> None:
    """Add one entry's values to `spans`, widening the time of each; new values past MAX_SIGHTINGS are dropped."""
    for kind, value in _entry_values(entry):
        key = (kind, value[:MAX_VALUE_CHARS], version)
        span = spans.get(key)
        if span is None:
            if len(spans) >= MAX_SIGHTINGS:
                continue
            span = spans[key] = _Span(None, None)
        span.widen(ts)


def observe(
    entries: Sequence[object], fallback_version: str | None, fallback_ts: str | None
) -> tuple[FormatSighting, ...]:
    """The format values `entries` hold, sorted by kind, value and version.

    A value takes its entry's own `version` when that's a non-empty string, else `fallback_version` (the
    session's most common version), else None; its times are the entry's `timestamp`, else `fallback_ts`.
    Non-object entries are skipped, as the parser skips them. Values are cut at MAX_VALUE_CHARS, and
    sightings past MAX_SIGHTINGS distinct ones are dropped.
    """
    spans: dict[_Key, _Span] = {}
    default_version = _text(fallback_version)
    default_ts = _text(fallback_ts)
    for raw in entries:
        entry = _object(raw)
        if entry is not None:
            _tally(
                spans,
                entry,
                _text(entry.get("version")) or default_version,
                _text(entry.get("timestamp")) or default_ts,
            )
    return tuple(
        FormatSighting(kind=kind, value=value, cc_version=version, first_seen=span.first, last_seen=span.last)
        for (kind, value, version), span in sorted(
            spans.items(), key=lambda kv: (kv[0][0].value, kv[0][1], kv[0][2] or "")
        )
    )
