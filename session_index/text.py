"""Shared text-cleaning and classification for Claude Code session transcripts.

The raw JSONL transcript is the only source of truth (DOMAIN.md); everything in
sessions.db is derived from it. Two independent readers parse it: the indexer's
full parse and topic_capture.py's live tail-read. Both need the same answer to
"what counts as noise in a user message" -- this module is that one answer
(roadmap F1), used by both instead of each keeping its own drifted copy. The match for
correction phrases (N8) is here too, for `parsing.py` and `hook_shape.py`.
"""

import re
from dataclasses import dataclass
from enum import Enum
from typing import cast


class EntryKind(Enum):
    REAL = "real"
    SLASH_COMMAND = "slash_command"
    SKILL_BODY = "skill_body"
    SYSTEM_NOISE = "system_noise"
    COMPACTION_SUMMARY = "compaction_summary"
    INTERRUPT = "interrupt"
    TOOL_RESULT_ONLY = "tool_result_only"


@dataclass
class CleanedEntry:
    kind: EntryKind
    text: str
    slash_name: str | None = None
    slash_args: str | None = None


_WRAPPER_TAGS = (
    "system-reminder",
    "local-command-caveat",
    "local-command-stdout",
    "local-command-stderr",
    "task-notification",
)
_WRAPPER_RE = re.compile(r"<(" + "|".join(_WRAPPER_TAGS) + r")>.*?</\1>", re.DOTALL)
_COMMAND_MESSAGE_RE = re.compile(r"<command-message>.*?</command-message>", re.DOTALL)
_COMMAND_NAME_RE = re.compile(r"<command-name>(.*?)</command-name>", re.DOTALL)
_COMMAND_ARGS_RE = re.compile(r"<command-args>(.*?)</command-args>", re.DOTALL)

_SKILL_BODY_PREFIX = "Base directory for this skill:"
_INTERRUPT_PREFIX = "[Request interrupted by user"


def extract_text_from_content(content: object) -> str:
    """Pull plain text out of a message.content value: a string, or a list of blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in cast("list[object]", content):
            block = cast("dict[str, str]", item) if isinstance(item, dict) else {}
            if block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(item, str):
                parts.append(item)
        return " ".join(parts)
    return ""


def strip_wrappers(raw_text: str) -> str:
    """Remove <system-reminder>/<local-command-*>/<task-notification> blocks (tag and
    content together) and bare <command-message> tags. Leaves real text untouched."""
    if not raw_text:
        return ""
    cleaned = _WRAPPER_RE.sub("", raw_text)
    cleaned = _COMMAND_MESSAGE_RE.sub("", cleaned)
    return cleaned.strip()


def extract_slash_command(raw_text: str) -> tuple[str, str] | None:
    """If raw_text carries a <command-name>/<command-args> wrapper, return (name, args)."""
    name_match = _COMMAND_NAME_RE.search(raw_text)
    if not name_match:
        return None
    name = name_match.group(1).strip()
    args_match = _COMMAND_ARGS_RE.search(raw_text)
    args = args_match.group(1).strip() if args_match else ""
    return name, args


def is_skill_body(raw_text: str) -> bool:
    return raw_text.strip().startswith(_SKILL_BODY_PREFIX)


def is_interrupt(raw_text: str) -> bool:
    return raw_text.strip().startswith(_INTERRUPT_PREFIX)


def is_tool_result_only(content: object) -> bool:
    """True if a user entry's content is one or more tool_result blocks and nothing else."""
    if not isinstance(content, list) or not content:
        return False
    items = cast("list[object]", content)
    return all(
        isinstance(item, dict) and cast("dict[str, object]", item).get("type") == "tool_result" for item in items
    )


def classify_user_entry(entry: dict[str, object]) -> CleanedEntry:
    """Classify one raw `type: "user"` JSONL entry and extract its cleaned text.

    Takes the full decoded entry (not just message.content) so compaction-summary
    detection (isCompactSummary) can be read directly.
    """
    message = cast("dict[str, object]", entry.get("message") or {})
    content = message.get("content", "")

    if entry.get("isCompactSummary"):
        return CleanedEntry(kind=EntryKind.COMPACTION_SUMMARY, text=extract_text_from_content(content))

    if is_tool_result_only(content):
        return CleanedEntry(kind=EntryKind.TOOL_RESULT_ONLY, text="")

    raw_text = extract_text_from_content(content)
    slash = extract_slash_command(raw_text) if raw_text else None

    if not raw_text:
        result = CleanedEntry(kind=EntryKind.SYSTEM_NOISE, text="")
    elif is_interrupt(raw_text):
        result = CleanedEntry(kind=EntryKind.INTERRUPT, text="")
    elif slash:
        name, args = slash
        title = f"{name} {args}".strip() if args else name
        result = CleanedEntry(kind=EntryKind.SLASH_COMMAND, text=title, slash_name=name, slash_args=args)
    elif is_skill_body(raw_text):
        result = CleanedEntry(kind=EntryKind.SKILL_BODY, text="")
    else:
        cleaned = strip_wrappers(raw_text)
        result = (
            CleanedEntry(kind=EntryKind.REAL, text=cleaned)
            if cleaned
            else CleanedEntry(kind=EntryKind.SYSTEM_NOISE, text="")
        )

    return result


def clean_user_text(entry: dict[str, object]) -> str | None:
    """The cleaned real-text form of a user entry, or None if it isn't genuine
    user-authored content (noise, a skill body, a tool result, an interrupt, ...).

    Slash-command entries count as real: they're real signal about what the user did.
    """
    classified = classify_user_entry(entry)
    if classified.kind in (EntryKind.REAL, EntryKind.SLASH_COMMAND):
        return classified.text
    return None


def entry_kind(entry: dict[str, object]) -> EntryKind:
    """`classify_user_entry`'s kind for a user entry, typed for callers that read only the kind (the A3 footprint)."""
    return classify_user_entry(entry).kind


def normalize_for_match(text: str) -> str:
    """Lowercase, with curly apostrophes made straight, so a prompt typed
    with a curly apostrophe still matches a configured "that's"."""
    return text.lower().replace("\u2019", "'")


def is_correction(prompt: str, normalized_patterns: list[str]) -> bool:
    """True when a real user turn contains any correction pattern (N8) --
    a plain substring check, the patterns already normalized."""
    haystack = normalize_for_match(prompt)
    return any(pattern in haystack for pattern in normalized_patterns)
