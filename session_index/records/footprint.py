"""Records for the context footprint (A3): one transcript's turns (its API calls, with their usage) and the pieces
the model was sent, from `footprint_shape.measure`."""

from __future__ import annotations

from dataclasses import dataclass

from .base import TextEnum


class PieceKind(TextEnum):
    """What a footprint piece is (`session_footprint.kind`), stored as its value (A3 spec, piece kinds)."""

    SYSTEM = "system"
    TOOL_DEF = "tool_def"
    PROMPT = "prompt"
    TOOL_RESULT = "tool_result"
    MCP_RESULT = "mcp_result"
    SKILL = "skill"
    REMINDER = "reminder"
    HOOK = "hook"
    COMPACTION = "compaction"
    ASSISTANT = "assistant"
    OTHER = "other"


class FootprintGrouping(TextEnum):
    """`sessions footprint --by`, in the CLI's order (A3 D8)."""

    KIND = "kind"
    TOOL = "tool"
    MCP = "mcp"
    SKILL = "skill"
    REMINDER = "reminder"
    HOOK = "hook"
    TOOL_DEF = "tool_def"


@dataclass(frozen=True, slots=True, kw_only=True)
class Turn:
    """One API call: a distinct assistant message, numbered from 1 in transcript order, with its `usage`. Its
    context size is input plus cache-read plus cache-creation tokens."""

    turn: int
    ts: str | None
    model: str | None
    input_tokens: int
    cache_read_tokens: int
    cache_creation_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Piece:
    """One thing the model was sent, measured in UTF-8 bytes of the raw transcript text, and the turn it first went
    into. Its position in `Footprint.pieces` is its `seq`."""

    turn: int
    kind: PieceKind
    name: str | None
    size: int


@dataclass(frozen=True, slots=True, kw_only=True)
class Footprint:
    """A transcript's turns and pieces, each in transcript order."""

    turns: tuple[Turn, ...]
    pieces: tuple[Piece, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnRow:
    """`FootprintSQL.turns_of`: one turn's time and context size (input plus cache-read plus cache-creation)."""

    turn: int
    ts: str | None
    context_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class PieceRow:
    """`FootprintSQL.pieces_of`: one stored piece; `kind` is a `PieceKind` value, or one a later version adds."""

    turn: int
    kind: str
    name: str | None
    size: int


@dataclass(frozen=True, slots=True, kw_only=True)
class PieceGroup:
    """The pieces of one kind and name in a segment: how many, and their total bytes."""

    kind: str
    name: str | None
    count: int
    size: int


@dataclass(frozen=True, slots=True, kw_only=True)
class FootprintTotal:
    """One `sessions footprint --by` row (`by_group`): a group's pieces across sessions, their total bytes and
    how many sessions they came from. `label` is None for pieces without a name."""

    label: str | None
    size: int
    pieces: int
    session_count: int


@dataclass(frozen=True, slots=True, kw_only=True)
class TurnLine:
    """One turn as `sessions footprint <session>` lists it. `unexplained` (estimated tokens) is None when the
    context size dropped; `largest` is None for a turn no piece went into."""

    turn: int
    ts: str | None
    context_tokens: int
    growth: int
    unexplained: int | None
    largest: PieceRow | None


@dataclass(frozen=True, slots=True, kw_only=True)
class Segment:
    """The turns from one drop in context size (or the start) to the next, and their largest piece groups."""

    first_turn: int
    last_turn: int
    top: tuple[PieceGroup, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionFootprint:
    """One session's footprint at one bytes-per-token ratio: every turn, the segments, and whether the transcript
    recorded request shapes (a `system` or `tool_def` piece)."""

    turns: tuple[TurnLine, ...]
    segments: tuple[Segment, ...]
    has_shapes: bool
