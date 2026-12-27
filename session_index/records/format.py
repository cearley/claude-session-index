"""Records for the format-drift canary (A5): what `format_shape.observe` sees in a transcript, and what
`sessions doctor format` reads and reports."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum


class FormatKind(TextEnum):
    """The kind of a transcript-format value (A5 D1); stored as its value."""

    TYPE = "type"  # an entry's `type`
    SUBTYPE = "subtype"  # `<type>/<subtype>`: a `system` subtype, or an `attachment`'s attachment type
    BLOCK = "block"  # `<type>:<block type>`: a content block in `message.content`
    FIELD = "field"  # `<type>.<key>`, `<type>.message.<key>` or `<type>.message.usage.<key>`


@dataclass(frozen=True, slots=True, kw_only=True)
class FormatSighting:
    """One format value one transcript holds, under one Claude Code version."""

    kind: FormatKind
    value: str
    cc_version: str | None  # None when neither the entry nor its session carries a version
    first_seen: str | None  # earliest entry timestamp it was seen at; None when the transcript has none
    last_seen: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservationRow:
    """A `format_observations` row with its value's acknowledgement (FormatSQL.observations)."""

    kind: str
    value: str
    cc_version: str | None
    first_seen: str | None
    last_seen: str | None
    sample_session_id: str
    acked_at: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class FormatCoverage:
    """How many indexed sessions have been observed (FormatSQL.coverage)."""

    indexed: int
    observed: int


@dataclass(frozen=True, slots=True, kw_only=True)
class DriftRow:
    """One row of `sessions doctor format` (D5): a value not on the known list, across every version it was seen
    in, with the parts of an unknown entry type folded into that type's row."""

    kind: FormatKind
    value: str
    first_seen: str | None  # the earliest first_seen across versions
    version: str | None  # the lowest version, compared as dotted integers
    sample_session_id: str  # from the version row with the latest last_seen
    acked_at: str | None
    parts: tuple[tuple[FormatKind, str], ...]  # an unknown type's subtypes, blocks and fields shown on its row
