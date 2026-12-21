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
