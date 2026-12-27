"""The context-footprint pure pass (A3 D2-D6): a transcript's turns (its API calls, with their usage) and the pieces
the model was sent, each measured in UTF-8 bytes of the raw transcript text and assigned the turn it first went into.

Part of the parsing boundary with `parsing.py`, `format_shape.py` and `subagent_shape.py` (DOMAIN.md invariant 4):
pure, entries in, records out, no DB, config or filesystem. `transcript_scan.scan` calls it. It imports only
`records`, `text` and the stdlib. What the transcript records of each request is in DOMAIN.md, "What the model is
sent (A3)".
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import cast

try:
    from . import text
    from .records import Footprint, Piece, PieceKind, Turn
except ImportError:
    import text
    from records import Footprint, Piece, PieceKind, Turn

INLINE = "inline"  # the name of a <system-reminder> block cut out of user or tool-result text
SYNTHETIC_MODEL = "<synthetic>"  # assistant entries Claude Code makes itself, not the API
MCP_PREFIX = "mcp__"
HOOK_ATTACHMENT_PREFIX = "hook_"
SKILL_TOOL = "Skill"

_Entry = Mapping[str, object]
# Tags may carry attributes (`<system-reminder id="...">`, seen in rendered attachments), on the closing tag too.
_REMINDER_RE = re.compile(r"<system-reminder\b[^>]*>.*?</system-reminder\b[^>]*>", re.DOTALL)
_FEEDBACK_RE = re.compile(r"^(\w+) hook feedback:")
_HOOK_FIELDS = ("hookText", "hookKinds", "hookFeedback")
_SKILL_FIELDS = ("invokedSkill", "sourceToolUseID")
# What text.classify_user_entry's kinds count as. TOOL_RESULT_ONLY has no text of its own: its results are pieces.
_CLASS_KINDS = {
    text.EntryKind.REAL: PieceKind.PROMPT,
    text.EntryKind.SLASH_COMMAND: PieceKind.PROMPT,
    text.EntryKind.INTERRUPT: PieceKind.PROMPT,
    text.EntryKind.SKILL_BODY: PieceKind.SKILL,
    text.EntryKind.COMPACTION_SUMMARY: PieceKind.COMPACTION,
    text.EntryKind.SYSTEM_NOISE: PieceKind.OTHER,
}
_USAGE_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")


@dataclass(slots=True)
class _Pending:
    """A piece not yet given a turn. Mutable so a message's later streamed chunks can add to its `assistant` piece."""

    kind: PieceKind
    name: str | None
    size: int


@dataclass(frozen=True, slots=True)
class _Shape:
    """A request shape: its system prompt text and each tool's definition as compact JSON."""

    system: str
    tools: Mapping[str, str]


def _obj(value: object) -> Mapping[str, object] | None:
    return cast("Mapping[str, object]", value) if isinstance(value, dict) else None


def _str(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _blocks(value: object) -> list[Mapping[str, object]]:
    if not isinstance(value, list):
        return []
    return [b for b in (_obj(v) for v in cast("list[object]", value)) if b is not None]


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _size(raw: str) -> int:
    return len(raw.encode("utf-8"))


def _compact_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _content_text(content: object) -> str:
    """A string, or the text of a list's `text` blocks; images, documents and other blocks have no text size."""
    if isinstance(content, str):
        return content
    return "".join(t for b in _blocks(content) if b.get("type") == "text" and isinstance(t := b.get("text"), str))


def _split_reminders(raw: str, kind: PieceKind, name: str | None) -> list[_Pending]:
    """`raw` as a piece of `kind`, with each <system-reminder> block cut out as its own `reminder` piece, in
    transcript order: the text around the blocks is one piece, placed where its first part is. An empty remainder
    adds no piece."""
    pieces: list[_Pending] = []
    rest: _Pending | None = None
    start = 0
    for match in [*_REMINDER_RE.finditer(raw), None]:
        before = raw[start : match.start() if match else len(raw)]
        if before and rest is None:
            rest = _Pending(kind, name, 0)
            pieces.append(rest)
        if rest is not None:
            rest.size += _size(before)
        if match:
            pieces.append(_Pending(PieceKind.REMINDER, INLINE, _size(match.group(0))))
            start = match.end()
    return pieces


def _assistant_size(content: object) -> int:
    """A message's text and tool calls (name plus compact input); thinking is redacted and not measured."""
    size = 0
    for block in _blocks(content):
        if block.get("type") == "text":
            size += _size(_content_text([block]))
        elif block.get("type") == "tool_use":
            size += _size(_str(block.get("name")) or "") + _size(_compact_json(block.get("input", {})))
    return size


def _skill_name(entry: _Entry, skill_calls: Mapping[str, str]) -> str | None:
    invoked = _obj(entry.get("invokedSkill"))
    if invoked is not None and _str(invoked.get("name")):
        return _str(invoked.get("name"))
    source = _str(entry.get("sourceToolUseID"))
    return skill_calls.get(source) if source else None


def _feedback_event(entry: _Entry, raw: str) -> str | None:
    """A hook-feedback entry's event: `hookFeedback.event`, else the word before ` hook feedback:` in its text."""
    feedback = _obj(entry.get("hookFeedback"))
    event = _str(feedback.get("event")) if feedback is not None else None
    if event:
        return event
    match = _FEEDBACK_RE.match(raw)
    return match.group(1) if match else None


def _meta_kind(entry: _Entry, raw: str, skill_calls: Mapping[str, str]) -> tuple[PieceKind, str | None] | None:
    """A meta entry's kind from its fields, in design D6's order; None when it has none of them (or isn't meta)."""
    if not entry.get("isMeta"):
        return None
    found: tuple[PieceKind, str | None] | None = None
    if entry.get("isCompactSummary"):
        found = PieceKind.COMPACTION, None
    elif any(entry.get(f) for f in _HOOK_FIELDS):
        found = PieceKind.HOOK, _feedback_event(entry, raw)
    elif any(entry.get(f) for f in _SKILL_FIELDS):
        found = PieceKind.SKILL, _skill_name(entry, skill_calls)
    elif entry.get("origin"):
        found = PieceKind.OTHER, None
    return found


def _text_kind(entry: _Entry, raw: str, skill_calls: Mapping[str, str]) -> tuple[PieceKind, str | None] | None:
    meta = _meta_kind(entry, raw, skill_calls)
    if meta is not None:
        return meta
    kind = _CLASS_KINDS.get(text.entry_kind(cast("dict[str, object]", entry)))
    if kind is None:
        return None
    return kind, _skill_name(entry, skill_calls) if kind is PieceKind.SKILL else None


def _result_pieces(block: Mapping[str, object], tool_names: Mapping[str, str]) -> list[_Pending]:
    tool_use_id = _str(block.get("tool_use_id"))
    name = tool_names.get(tool_use_id) if tool_use_id else None
    kind = PieceKind.MCP_RESULT if name and name.startswith(MCP_PREFIX) else PieceKind.TOOL_RESULT
    return _split_reminders(_content_text(block.get("content")), kind, name)


def _user_pieces(entry: _Entry, tool_names: Mapping[str, str], skill_calls: Mapping[str, str]) -> list[_Pending]:
    """A user entry's tool results, then its own text (kind from its meta fields, else from text.py)."""
    message = _obj(entry.get("message")) or {}
    content = message.get("content")
    pieces: list[_Pending] = []
    for block in _blocks(content):
        if block.get("type") == "tool_result":
            pieces += _result_pieces(block, tool_names)
    raw = _content_text(content)
    kind = _text_kind(entry, raw, skill_calls) if raw else None
    if kind is not None:
        pieces += _split_reminders(raw, *kind)
    return pieces


def _attachment_piece(entry: _Entry) -> _Pending | None:
    """A rendered attachment: `hook` named by its hook event for a `hook_*` type, else `reminder` named by type.
    Without `rendered` the model isn't sent it."""
    if not isinstance(entry.get("rendered"), list):
        return None
    size = sum(_size(_content_text(r.get("content"))) for r in _blocks(entry.get("rendered")))
    attachment = _obj(entry.get("attachment")) or {}
    kind_name = _str(attachment.get("type"))
    if kind_name and kind_name.startswith(HOOK_ATTACHMENT_PREFIX):
        return _Pending(PieceKind.HOOK, _str(attachment.get("hookEvent")) or _str(attachment.get("hookName")), size)
    return _Pending(PieceKind.REMINDER, kind_name, size)


def _parse_shape(entry: _Entry) -> tuple[str, _Shape] | None:
    shape_hash = _str(entry.get("shapeHash"))
    shape = _obj(entry.get("shape"))
    if shape_hash is None or shape is None:
        return None
    system = "".join(_content_text([b]) for b in _blocks(shape.get("system")))
    tools = {name: _compact_json(t) for t in _blocks(shape.get("tools")) if (name := _str(t.get("name")))}
    return shape_hash, _Shape(system, tools)


def _shape_pieces(new: _Shape, old: _Shape | None) -> list[_Pending]:
    """The system prompt and tool definitions `new` sends that `old` (the previous turn's shape) didn't."""
    pieces: list[_Pending] = []
    if new.system and (old is None or new.system != old.system):
        pieces.append(_Pending(PieceKind.SYSTEM, None, _size(new.system)))
    for name, definition in new.tools.items():
        if old is None or old.tools.get(name) != definition:
            pieces.append(_Pending(PieceKind.TOOL_DEF, name, _size(definition)))
    return pieces


@dataclass(slots=True)
class _Walk:
    """The state of one walk in transcript order (design D3)."""

    turns: list[Turn] = field(default_factory=list[Turn])
    pieces: list[Piece] = field(default_factory=list[Piece])
    pending: list[_Pending] = field(default_factory=list[_Pending])  # since the last request
    sealed: list[_Pending] = field(default_factory=list[_Pending])  # sent by the requests since the last turn
    requests: int = 0  # api-request entries since the last turn
    request_shape: str | None = None  # the last such request's shapeHash
    shapes: dict[str, _Shape] = field(default_factory=dict[str, _Shape])
    last_shape: _Shape | None = None  # the last turn's known shape
    seen: set[str] = field(default_factory=set[str])  # message ids already made turns
    open_message: tuple[str, _Pending] | None = None  # the last turn's message id and its assistant piece
    tool_names: dict[str, str] = field(default_factory=dict[str, str])  # tool_use id -> tool name
    skill_calls: dict[str, str] = field(default_factory=dict[str, str])  # Skill tool_use id -> skill

    def feed(self, entry: _Entry) -> None:
        kind = entry.get("type")
        if kind == "assistant":
            self._assistant(entry)
        elif kind == "user":
            self.pending += _user_pieces(entry, self.tool_names, self.skill_calls)
        elif kind == "attachment":
            piece = _attachment_piece(entry)
            if piece is not None:
                self.pending.append(piece)
        elif kind == "api-request":
            self.sealed += self.pending
            self.pending = []
            self.requests += 1
            self.request_shape = _str(entry.get("shapeHash"))
        elif kind == "api-request-shape" and (parsed := _parse_shape(entry)) is not None:
            self.shapes[parsed[0]] = parsed[1]

    def _note_calls(self, content: object) -> None:
        for block in _blocks(content):
            call_id, name = _str(block.get("id")), _str(block.get("name"))
            if block.get("type") != "tool_use" or call_id is None or name is None:
                continue
            self.tool_names[call_id] = name
            skill = _str((_obj(block.get("input")) or {}).get("skill"))
            if name == SKILL_TOOL and skill:
                self.skill_calls[call_id] = skill

    def _assistant(self, entry: _Entry) -> None:
        message = _obj(entry.get("message")) or {}
        content = message.get("content")
        self._note_calls(content)
        usage = _obj(message.get("usage"))
        if usage is None or message.get("model") == SYNTHETIC_MODEL:
            return
        message_id = _str(message.get("id"))
        if message_id is not None and message_id in self.seen:
            if self.open_message is not None and self.open_message[0] == message_id:
                self.open_message[1].size += _assistant_size(content)
            return
        self._close_turn(_str(entry.get("timestamp")), _str(message.get("model")), usage)
        piece = _Pending(PieceKind.ASSISTANT, None, _assistant_size(content))
        self.pending.append(piece)
        if message_id is not None:
            self.seen.add(message_id)
            self.open_message = (message_id, piece)

    def _close_turn(self, ts: str | None, model: str | None, usage: Mapping[str, object]) -> None:
        number = len(self.turns) + 1
        tokens = [_int(usage.get(f)) for f in _USAGE_FIELDS]
        self.turns.append(
            Turn(
                turn=number,
                ts=ts,
                model=model,
                input_tokens=tokens[0],
                cache_read_tokens=tokens[1],
                cache_creation_tokens=tokens[2],
                output_tokens=tokens[3],
            )
        )
        shape = self.shapes.get(self.request_shape) if self.request_shape else None
        sent = _shape_pieces(shape, self.last_shape) if shape is not None else []
        if self.requests:
            sent += self.sealed
            self.sealed = []
        else:  # no request recorded (before Claude Code 2.1.322): everything since the last turn
            sent += self.pending
            self.pending = []
        self.pieces += [Piece(turn=number, kind=p.kind, name=p.name, size=p.size) for p in sent]
        self.last_shape = shape or self.last_shape
        self.requests, self.request_shape = 0, None


def measure(entries: Sequence[_Entry]) -> Footprint:
    """The transcript's turns and pieces. Pieces after the last turn are dropped: no request sent them."""
    walk = _Walk()
    for entry in entries:
        walk.feed(entry)
    return Footprint(turns=tuple(walk.turns), pieces=tuple(walk.pieces))
