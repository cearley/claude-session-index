#!/usr/bin/env python3
"""
Session topic capture — hook script for live topic tracking.

Single script handles all 4 hook events via CLAUDE_HOOK_EVENT_NAME env var:
- UserPromptSubmit: Every 10 real user turns, extract topic from recent messages
- PreCompact: Always capture (last chance before context loss). Fires before
  the compaction summary exists, so this uses the last real prompt.
- PostCompact: Capture from the payload's compact_summary (no transcript read)
- SessionEnd: Remove the session's topics_dir/{session_id}.txt file and state
  entry, prune other sessions' stale leftovers, capture a final topic, then
  re-index this session

Topic extraction: parse last 3 user messages from JSONL, take first
substantive sentence of most recent, truncate to 60 chars. No API calls.

Writes to:
1. topics_dir/{session_id}.txt (statusLine reads this; removed at SessionEnd)
2. session_topics table in sessions.db
"""

import importlib
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import cast

try:
    from . import config
    from . import text as text_rules
    from .sql import IndexerSQL
    from .sql import connect as sql_connect
except ImportError:
    import config
    import text as text_rules
    from sql import IndexerSQL
    from sql import connect as sql_connect

# Config
TOPIC_INTERVAL = 10  # Capture topic every N real user turns
STALE_AFTER = timedelta(days=7)  # leftovers from sessions that never reached SessionEnd
STATE_FILE = Path.home() / ".session-index" / "topic-capture-state.json"

# Topic-worthiness noise (filler/non-answers) -- separate from harness-wrapper
# noise, which text_rules.strip_wrappers/is_skill_body/is_interrupt now handle
# the same way the indexer does (F1: one shared answer to "what is noise").
SKIP_PATTERNS = [
    r"^(yes|no|ok|sure|thanks|thank you|yep|nope|cool|great|good|fine|hmm|ah|oh)\b",
    r"^/$",  # slash commands
    r"^This session has ended",
    r"^Please curate the memories",
    r"^implement the following plan",
]
SKIP_RE = [re.compile(p, re.IGNORECASE) for p in SKIP_PATTERNS]

# PostCompact `compact_summary` shape: <summary>1. Primary Request and Intent: ...
# 2. ...</summary>, sometimes preceded by an <analysis> block.
_SUMMARY_WRAPPER_RE = re.compile(r"<analysis>.*?</analysis>|</?summary>", re.DOTALL)
_PRIMARY_REQUEST_RE = re.compile(r"Primary Request and Intent:\s*(.+?)(?=\n\s*\d+\.\s|\Z)", re.DOTALL)


def _read_payload() -> dict[str, object]:
    """The hook's JSON object from stdin, or {} when there is none or it isn't a JSON object."""
    try:
        if sys.stdin.isatty():
            return {}
        payload: object = json.loads(sys.stdin.read())
    # A malformed or unreadable payload means no payload: the hook must not fail the user's turn.
    except Exception:
        return {}
    return cast("dict[str, object]", payload) if isinstance(payload, dict) else {}


# Read stdin once at module level (hooks receive a JSON object on stdin)
_STDIN_DATA = _read_payload()


def get_session_id() -> str:
    """Get session ID from stdin JSON (reliable) or env var (fallback)."""
    sid = _STDIN_DATA.get("session_id")
    if isinstance(sid, str) and sid:
        return sid
    return os.environ.get("CLAUDE_SESSION_ID", "unknown")


def get_hook_event() -> str:
    """Determine which hook event triggered us. Passed as CLI arg."""
    if len(sys.argv) > 1:
        return sys.argv[1]
    return os.environ.get("CLAUDE_HOOK_EVENT_NAME", "unknown")


def get_exchange_count(session_path: Path) -> int:
    """Count real user turns (real prompts and slash commands, per
    text.classify_user_entry) in a session's JSONL -- the same count the
    indexer stores as exchange_count. Tool results and other noise entries
    don't count. Counted from the file rather than an exchange counter state
    file, which lumped all sessions under 'unknown' (broken CLAUDE_SESSION_ID).
    """
    if not session_path or not session_path.exists():
        return 0
    count = 0
    try:
        with open(session_path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                entry = _user_entry(line)
                if entry and text_rules.classify_user_entry(cast("dict[str, object]", entry)).kind in _REAL_TURN_KINDS:
                    count += 1
    except OSError:
        pass
    return count


_REAL_TURN_KINDS = (text_rules.EntryKind.REAL, text_rules.EntryKind.SLASH_COMMAND)


def _user_entry(line: str) -> dict | None:
    """The decoded entry if this JSONL line is a `type: "user"` entry. The
    substring check skips decoding every assistant/tool line."""
    if '"user"' not in line:
        return None
    try:
        entry = json.loads(line)
    except json.JSONDecodeError:
        return None
    return entry if isinstance(entry, dict) and entry.get("type") == "user" else None


def load_state() -> dict:
    # A missing, corrupt, unreadable or non-object state file starts fresh: the hook must not fail the user's turn.
    try:
        state: object = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    except Exception:
        state = None
    if not isinstance(state, dict):
        return {}
    return cast("dict[str, object]", state)


def _stamp(entry: dict) -> dict:
    return {**entry, "updated_at": datetime.now().isoformat()}


def prune_stale(state: dict) -> dict:
    """Drop leftovers from sessions that never reached SessionEnd (crashed or
    killed): state entries not updated within STALE_AFTER, and topic files
    not modified within it. Entries written before entries carried an
    updated_at are stamped now rather than dropped."""
    cutoff = datetime.now() - STALE_AFTER
    kept = {}
    for sid, entry in state.items():
        updated = _parse_time(entry.get("updated_at")) if isinstance(entry, dict) else None
        if updated is None:
            kept[sid] = _stamp(entry if isinstance(entry, dict) else {})
        elif updated >= cutoff:
            kept[sid] = entry
    topic_dir = config.get_topics_dir()
    if topic_dir.is_dir():
        for topic_file in topic_dir.glob("*.txt"):
            try:  # another hook process may remove it first
                if datetime.fromtimestamp(topic_file.stat().st_mtime) < cutoff:
                    topic_file.unlink(missing_ok=True)
            except OSError:
                continue
    return kept


def _parse_time(value) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def save_state(state: dict):
    """Write the state file atomically, so a hook reading it concurrently
    never sees a half-written file (and saves `{}` over everyone's state)."""
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state))
    os.replace(tmp, STATE_FILE)


def find_session_file(session_id: str) -> Path | None:
    """Find session JSONL file across all configured project dirs."""
    for projects_dir in config.get_projects_dirs():
        if not projects_dir.exists():
            continue
        for project_dir in projects_dir.iterdir():
            if not project_dir.is_dir():
                continue
            candidate = project_dir / f"{session_id}.jsonl"
            if candidate.exists():
                return candidate
    return None


def extract_recent_user_messages(session_path: Path, count: int = 3) -> list[str]:
    """Extract last N user messages from JSONL (efficient tail read)."""
    messages = []
    try:
        # Read from end — efficient for large files
        with open(session_path, encoding="utf-8", errors="ignore") as f:
            # For speed, read last 200KB (enough for recent messages)
            f.seek(0, 2)
            file_size = f.tell()
            read_size = min(file_size, 200_000)
            f.seek(max(0, file_size - read_size))

            lines = f.readlines()

        # Parse in reverse to find user messages
        for line in reversed(lines):
            content = _candidate_text(line)
            if not content or len(content) < 15:
                continue

            # Skip topic-unworthy filler
            if any(p.search(content) for p in SKIP_RE):
                continue

            messages.append(content)
            if len(messages) >= count:
                break

    except Exception as e:
        print(f"Error reading session: {e}", file=sys.stderr)

    messages.reverse()  # Chronological order
    return messages


def _candidate_text(line: str) -> str | None:
    """A JSONL line's topic-candidate text, per text.classify_user_entry (the
    indexer's rules): a real prompt's cleaned text, or a slash command's
    arguments. Everything else (tool results, compaction summaries,
    interrupts, skill bodies, noise, bare slash commands) yields None."""
    entry = _user_entry(line)
    if not entry:
        return None
    classified = text_rules.classify_user_entry(cast("dict[str, object]", entry))
    if classified.kind == text_rules.EntryKind.REAL:
        return classified.text
    if classified.kind == text_rules.EntryKind.SLASH_COMMAND:
        return classified.slash_args or None
    return None


def extract_topic(messages: list[str]) -> str | None:
    """Extract a concise topic from recent user messages.

    Strategy: take the most recent substantive message, extract first
    sentence/clause, truncate to 60 chars.
    """
    if not messages:
        return None

    # Use most recent message
    msg = messages[-1]

    # Strip system reminder content
    msg = re.sub(r"<system-reminder>.*?</system-reminder>", "", msg, flags=re.DOTALL)

    # Strip markdown formatting
    msg = re.sub(r"```[\s\S]*?```", "", msg)  # code blocks
    msg = re.sub(r"`[^`]+`", "", msg)  # inline code
    msg = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", msg)  # links
    msg = re.sub(r"[#*_~]+", "", msg)  # formatting chars

    # Clean whitespace
    msg = " ".join(msg.split())
    msg = msg.strip()

    if not msg or len(msg) < 10:
        # Fall back to second most recent
        if len(messages) >= 2:
            return extract_topic(messages[:-1])
        return None

    # Extract first sentence/clause
    # Split on sentence boundaries
    sentences = re.split(r"[.!?]\s+", msg)
    topic = sentences[0].strip()

    # If first sentence is too long, take first clause
    if len(topic) > 60:
        clauses = re.split(r"[,;:—–\-]\s+", topic)
        topic = clauses[0].strip()

    # Final truncation
    if len(topic) > 60:
        topic = topic[:57] + "..."

    # Capitalize first letter
    if topic:
        topic = topic[0].upper() + topic[1:]

    return topic


def write_topic_file(session_id: str, topic: str):
    """Write topic to the statusLine-readable file."""
    topic_dir = config.get_topics_dir()
    topic_dir.mkdir(parents=True, exist_ok=True)
    topic_file = topic_dir / f"{session_id}.txt"
    topic_file.write_text(topic)


def write_topic_db(session_id: str, topic: str, source: str, exchange_number: int | None = None):
    """Write topic to the sessions database."""
    try:
        conn = sql_connect(config.get_db_path())
        conn.execute(
            IndexerSQL.insert_topic,
            (session_id, topic, datetime.now().isoformat(), exchange_number, source),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        # DB might not exist yet if backfill hasn't run — that's OK
        print(f"Topic DB write skipped: {e}", file=sys.stderr)


def _sibling(name: str) -> ModuleType:
    """Import a sibling module on first use, so events that don't need it don't load it (script mode too)."""
    return importlib.import_module(f".{name}", __package__) if __package__ else importlib.import_module(name)


def trigger_full_index(session_id: str, session_path: Path):
    """Trigger a full session index update."""
    try:
        indexer_class = _sibling("indexer").SessionIndexer
    except ImportError:
        print("SessionIndexer not available — skipping full index", file=sys.stderr)
        return
    try:
        indexer = indexer_class()
        indexer.connect()
        indexer.index_session(file_path=str(session_path))
        indexer.close()
    except Exception as e:
        print(f"Full index failed: {e}", file=sys.stderr)


def start_archive_copy(session_path: Path, *, transcript_only: bool) -> None:
    """Start the detached archive copy (A1 D4); imported here so UserPromptSubmit doesn't load it."""
    _sibling("archive_spawn").start_copy(session_path, transcript_only=transcript_only)


def handle_user_prompt_submit(session_id: str):
    """Handle UserPromptSubmit — periodic topic capture."""
    # Find session file first (needed for exchange counting)
    session_path = find_session_file(session_id)
    if not session_path:
        return

    exchange_count = get_exchange_count(session_path)

    # Check if we should capture at this interval
    state = load_state()
    session_state = state.get(session_id, {"last_capture_at": 0})
    last_capture = session_state.get("last_capture_at", 0)
    if last_capture > exchange_count:
        # Written before captures counted real turns (it held raw user-line
        # counts); the real-turn count only grows, so this point is stale.
        last_capture = 0

    # Capture at intervals: 10, 20, 30, etc.
    if exchange_count < TOPIC_INTERVAL:
        return
    if exchange_count - last_capture < TOPIC_INTERVAL:
        return

    messages = extract_recent_user_messages(session_path)
    topic = extract_topic(messages)
    if not topic:
        return

    # Write to topic file + DB
    write_topic_file(session_id, topic)
    write_topic_db(session_id, topic, "hook_periodic", exchange_count)

    # Update state
    state[session_id] = _stamp({"last_capture_at": exchange_count})
    save_state(state)


def handle_pre_compact(session_id: str):
    """Handle PreCompact — always capture (last chance before context loss)."""
    session_path = find_session_file(session_id)
    if not session_path:
        return
    start_archive_copy(session_path, transcript_only=True)  # detached; the sidecars are left to the pass

    messages = extract_recent_user_messages(session_path, count=5)
    topic = extract_topic(messages)
    if not topic:
        return

    exchange_count = get_exchange_count(session_path)
    write_topic_file(session_id, topic)
    write_topic_db(session_id, topic, "hook_precompact", exchange_count)


def summary_topic_text(summary: str) -> str:
    """The part of a PostCompact `compact_summary` worth turning into a topic.

    The summary is a <summary> block of numbered sections; section 1 ("Primary
    Request and Intent") says what the session is about. Without that heading,
    the whole cleaned summary is used.
    """
    body = text_rules.strip_wrappers(_SUMMARY_WRAPPER_RE.sub("", summary))
    match = _PRIMARY_REQUEST_RE.search(body)
    return match.group(1).strip() if match else body


def handle_post_compact(session_id: str):
    """Handle PostCompact — store the compaction summary (only this hook receives it).

    Added alongside, not instead of, PreCompact's earlier last-prompt capture.
    """
    summary = _STDIN_DATA.get("compact_summary")
    if not isinstance(summary, str):
        return
    topic = extract_topic([summary_topic_text(summary)])
    if not topic:
        return

    session_path = find_session_file(session_id)
    exchange_count = get_exchange_count(session_path) if session_path else None
    write_topic_file(session_id, topic)
    write_topic_db(session_id, topic, "hook_postcompact", exchange_count)


def handle_session_end(session_id: str):
    """Handle SessionEnd — cleanup, final topic, then a re-index of this session.

    Cleanup comes first: the status-line topic file and the state entry are
    no longer needed, and SessionEnd's short hook timeout may cut off the index
    pass. Leftovers from sessions that never got a SessionEnd are pruned too.
    """
    (config.get_topics_dir() / f"{session_id}.txt").unlink(missing_ok=True)
    state = load_state()
    state.pop(session_id, None)
    try:
        state = prune_stale(state)
    except OSError as e:  # housekeeping only -- never block the real work below
        print(f"Topic-capture prune skipped: {e}", file=sys.stderr)
    save_state(state)

    session_path = find_session_file(session_id)
    if not session_path:
        return
    start_archive_copy(session_path, transcript_only=False)  # detached, before the topic and re-index (A1 D4)

    # Capture final topic (DB timeline only -- the topic file is gone)
    messages = extract_recent_user_messages(session_path, count=5)
    topic = extract_topic(messages)
    if topic:
        exchange_count = get_exchange_count(session_path)
        write_topic_db(session_id, topic, "hook_session_end", exchange_count)

    # Re-index this session's transcript
    trigger_full_index(session_id, session_path)


def main():
    session_id = get_session_id()
    if session_id == "unknown":
        sys.exit(0)

    hook_event = get_hook_event()

    if hook_event == "UserPromptSubmit":
        handle_user_prompt_submit(session_id)
    elif hook_event == "PreCompact":
        handle_pre_compact(session_id)
    elif hook_event == "PostCompact":
        handle_post_compact(session_id)
    elif hook_event == "SessionEnd":
        handle_session_end(session_id)
    else:
        # Unknown event — do nothing
        pass


if __name__ == "__main__":
    main()
