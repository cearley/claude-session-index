"""Records for the format-drift canary (A5): what `format_shape.observe` sees in a transcript."""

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
