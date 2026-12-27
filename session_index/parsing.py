"""Pure transcript parsing -- the sole boundary (DOMAIN.md invariant 4,
alongside topic_capture.py's own tail-reader) for turning one session's raw
JSONL entries into facts about that transcript.

Imports only `text.py` (F1's shared cleaning module) and the stdlib -- never
`config`, `sqlite3`, or `indexer`. `idle_gap_minutes` is the one config value
genuinely needed (for activity-by-day) and is passed in explicitly by the
caller instead of being read from config here.

`TranscriptFacts` is shaped like *the transcript* -- tools, agents, skills,
model usage, files touched, activity by day, etc. -- not like a `sessions`
table row. Mapping facts onto the SQLite schema, resolving project identity
(needs config + a filesystem walk) and client (needs config), and deciding
`is_automated` (mixes these facts with the `exclude_projects` config policy)
all stay in `indexer.py`, which consumes `scan_transcript`'s output.
"""

import json
from datetime import datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import TypedDict, cast

try:
    from . import text as text_rules
    from .records import Event, EventKind, FileTouch, ModelUsage, TranscriptFacts
except ImportError:
    import text as text_rules
    from records import Event, EventKind, FileTouch, ModelUsage, TranscriptFacts

# Bump whenever a parse's output changes in a way existing rows should pick up: a row stamped older is re-parsed
# even when its file's hash hasn't changed (DOMAIN.md invariant 2). 15: project_id became the full git-root/cwd
# path. 16: records format observations (A5 D7); scan_transcript's output is unchanged, so its re-parse rebuilt
# every table as it was and observed each source and archive copy once. 17: subagents (A2 D6). 18: footprints (A3).
PARSER_VERSION = 18


# First-line patterns that make bad auto-titles.
_SKIP_TITLE_PREFIXES = (
    "#",  # Markdown headers (## Curation Data, etc.)
    "You are",  # Agent system prompts
    "Caveat:",  # System caveats injected by hooks
    "Explore the",  # Agent exploration prompts
)


def _pick_title_from_prompts(user_prompts: list[str]) -> str | None:
    """Pick the best user message to use as auto-title, skipping system noise."""
    for prompt in user_prompts[:5]:
        first_line = prompt.strip().split("\n")[0].strip()
        if len(first_line) <= 10:
            continue
        if any(first_line.startswith(p) for p in _SKIP_TITLE_PREFIXES):
            continue
        if len(first_line) > 80:
            return first_line[:77] + "..."
        return first_line
    return None


def _track_session_context(entry: dict, cwd_counts: dict, version_counts: dict, entrypoint_counts: dict) -> str | None:
    """Tally one entry's cwd/version/entrypoint (most-common wins) and return
    its gitBranch, if any, so the caller can keep the last-seen value (F5,
    fixes B6/G6 -- cwd/version rarely change mid-session, but branch does,
    e.g. on `git checkout`)."""
    cwd = entry.get("cwd")
    if cwd:
        cwd_counts[cwd] = cwd_counts.get(cwd, 0) + 1
    version = entry.get("version")
    if version:
        version_counts[version] = version_counts.get(version, 0) + 1
    entrypoint = entry.get("entrypoint")
    if entrypoint:
        entrypoint_counts[entrypoint] = entrypoint_counts.get(entrypoint, 0) + 1
    return entry.get("gitBranch")


def _resolve_context_counts(cwd_counts: dict, version_counts: dict, entrypoint_counts: dict) -> tuple:
    """Reduce the per-entry cwd/version/entrypoint tallies to one most-common
    value each. Project identity (needs config + a filesystem walk) is
    resolved by the caller from the returned cwd, not here."""
    cwd = max(cwd_counts, key=cwd_counts.get) if cwd_counts else None
    cc_version = max(version_counts, key=version_counts.get) if version_counts else None
    entrypoint = max(entrypoint_counts, key=entrypoint_counts.get) if entrypoint_counts else None
    return cwd, cc_version, entrypoint


def _extract_tool_usage(entry: dict, tools: dict, agents: dict, skills: dict) -> None:
    """Count tool_use blocks in one assistant entry; routes Agent/Task to
    `agents` and Skill to `skills` (F2, fixes B3/G3)."""
    msg_content = entry.get("message", {}).get("content", [])
    if not isinstance(msg_content, list):
        return
    for item in msg_content:
        if not (isinstance(item, dict) and item.get("type") == "tool_use"):
            continue
        tool = item.get("name", "")
        tools[tool] = tools.get(tool, 0) + 1
        tool_input = item.get("input", {}) or {}

        if tool in ("Agent", "Task"):
            agent_type = tool_input.get("subagent_type") or "general-purpose"
            agents[agent_type] = agents.get(agent_type, 0) + 1
        elif tool == "Skill":
            skill_name = tool_input.get("skill")
            if skill_name:
                key = (skill_name, "tool")
                skills[key] = skills.get(key, 0) + 1


def _extract_file_usage(entry: dict, files: dict, timestamp: str | None) -> None:
    """Tally Read/Edit/Write/MultiEdit/NotebookEdit tool_use paths touched in
    one assistant entry (N2, fixes G2). Grep/Glob path arguments are
    deliberately excluded -- a search root isn't a file "touched"."""
    msg_content = entry.get("message", {}).get("content", [])
    if not isinstance(msg_content, list):
        return
    path_keys = {
        "Read": "file_path",
        "Edit": "file_path",
        "Write": "file_path",
        "MultiEdit": "file_path",
        "NotebookEdit": "notebook_path",
    }
    for item in msg_content:
        if not (isinstance(item, dict) and item.get("type") == "tool_use"):
            continue
        tool = item.get("name", "")
        path_key = path_keys.get(tool)
        if not path_key:
            continue
        path = (item.get("input", {}) or {}).get(path_key)
        if not path:
            continue
        row = files.setdefault((path, tool), {"count": 0, "first_ts": timestamp, "last_ts": timestamp})
        row["count"] += 1
        row["last_ts"] = timestamp


class _FileTally(TypedDict):
    """One (path, op)'s running tally in `_extract_file_usage`."""

    count: int
    first_ts: str | None
    last_ts: str | None


def _build_file_rows(files: dict, cwd: str | None) -> list[FileTouch]:
    """Resolve each tallied (path, op) into a session_files row, computing
    rel_path relative to the session's resolved cwd when possible (N2, fixes
    G2)."""
    rows = []
    for (path, op), usage in cast("dict[tuple[str, str], _FileTally]", files).items():
        rel_path = None
        if cwd:
            try:
                rel_path = str(Path(path).relative_to(cwd))
            except ValueError:
                rel_path = None
        rows.append(
            FileTouch(
                path=path,
                rel_path=rel_path,
                op=op,
                count=usage["count"],
                first_ts=usage["first_ts"],
                last_ts=usage["last_ts"],
            )
        )
    return rows


def _extract_model_usage(entry: dict, model_usage: dict, seen_message_ids: set) -> None:
    """Tally one assistant entry's model + token usage, deduping streamed
    duplicate chunks by `message.id` (F6, shared with N4 -- verified Dec 2026
    that a duplicate chunk repeats the *final* usage, not a partial one, so
    skipping already-seen ids is correct, not just an approximation)."""
    msg = entry.get("message", {})
    model = msg.get("model")
    if not model:
        return
    msg_id = msg.get("id")
    if msg_id:
        if msg_id in seen_message_ids:
            return
        seen_message_ids.add(msg_id)
    row = model_usage.setdefault(
        model,
        {
            "messages": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    )
    row["messages"] += 1
    usage = msg.get("usage") or {}
    for field_name in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
        row[field_name] += usage.get(field_name) or 0


def _resolve_model(model_usage: dict) -> tuple[str | None, list[ModelUsage]]:
    """Pick the session-level `model` as the most-used *non-synthetic* model
    by message count (F6, fixes B7 -- the old code kept whichever model the
    first assistant entry happened to use, which could be a synthetic/error
    placeholder like `<synthetic>`). Falls back to the most-used model overall
    if every model seen was synthetic. Also returns the full per-model
    breakdown for the `session_models` table (shared with N4)."""
    models = [ModelUsage(model=m, **usage) for m, usage in cast("dict[str, dict[str, int]]", model_usage).items()]
    if not models:
        return None, models
    real = [m for m in models if not m.model.startswith("<")]
    candidates = real or models
    best = max(candidates, key=lambda m: m.messages)
    return best.model, models


def _split_gap_across_days(start: datetime, end: datetime) -> dict:
    """One active gap's seconds, bucketed by the local calendar day(s) it
    spans (N5, serves UC3): a gap that crosses local midnight is split
    proportionally rather than attributed whole to its start or end day."""
    seconds_by_day = {}
    cursor = start
    while cursor < end:
        day_end = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=cursor.tzinfo)
        segment_end = min(end, day_end)
        seconds_by_day[cursor.date()] = seconds_by_day.get(cursor.date(), 0.0) + (segment_end - cursor).total_seconds()
        cursor = segment_end
    return seconds_by_day


def _compute_activity_by_day(timestamps: list[str], idle_gap_minutes: int) -> dict:
    """Active minutes per local calendar date (N5, serves UC3 -- feeds
    `sessions activity`). Gaps between consecutive timestamped entries longer
    than `idle_gap_minutes` are excluded entirely, not capped."""
    idle_gap_seconds = idle_gap_minutes * 60
    parsed = []
    for ts in timestamps:
        try:
            parsed.append(datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone())
        except ValueError:
            continue
    parsed.sort()
    seconds_by_day: dict = {}
    for prev, curr in pairwise(parsed):
        gap = (curr - prev).total_seconds()
        if gap > idle_gap_seconds:
            continue
        for day, secs in _split_gap_across_days(prev, curr).items():
            seconds_by_day[day] = seconds_by_day.get(day, 0.0) + secs
    return {day.isoformat(): int(secs / 60) for day, secs in seconds_by_day.items()}


def _compute_activity(timestamps: list[str], idle_gap_minutes: int) -> tuple[int, int]:
    """Active minutes (gaps over idle_gap_minutes don't count) and distinct
    local-calendar-day count (F4, fixes B5). active_minutes is the sum of the
    per-day breakdown (N5) so the two always agree exactly."""
    by_day_minutes = _compute_activity_by_day(timestamps, idle_gap_minutes)
    active_minutes = sum(by_day_minutes.values())
    local_dates = set()
    for ts in timestamps:
        try:
            local_dates.add(datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date())
        except ValueError:
            continue
    return active_minutes, len(local_dates)


def _resolve_duration(start_time: str | None, end_time: str | None) -> int | None:
    """Wall-clock span in minutes between the first and last timestamped
    entry, kept distinct from active_minutes (which excludes idle gaps)."""
    if not (start_time and end_time):
        return None
    try:
        s = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
        e = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
        return int((e - s).total_seconds() / 60)
    except ValueError:
        return None


_EVENT_DETAIL_CHARS = 100
# `name` of the `error` event for an API-error placeholder reply, as opposed
# to a failing tool result (named after its tool).
_API_ERROR_NAME = "api_error"
# First input key present wins as a tool event's `detail` -- a short hint at
# what the call was about, not a dump of its arguments.
_TOOL_DETAIL_KEYS = ("file_path", "notebook_path", "command", "pattern", "url", "query", "description")


def _add_event(events: list[Event], ts: str | None, kind: EventKind, name: str | None = None, detail=None) -> None:
    """Append one ordered event row (N7). `seq` is the row's position in the
    transcript's event stream -- timestamps tie, `seq` never does."""
    detail = str(detail).strip()[:_EVENT_DETAIL_CHARS] if detail else None
    events.append(Event(seq=len(events), ts=ts, kind=kind, name=name, detail=detail or None))


def _classify_tool_event(item: dict) -> tuple[EventKind, str, str | None]:
    """(kind, name, detail) for one tool_use block: Agent/Task become `agent`
    events named by subagent_type, Skill becomes `skill` named by the skill,
    everything else is a plain `tool` event named by the tool."""
    # Assumes string values, as the return type says; malformed input passes through unchanged, as before.
    tool = cast("str", item.get("name", ""))
    tool_input = cast("dict[str, str]", item.get("input", {}) or {})
    if tool in ("Agent", "Task"):
        return EventKind.AGENT, tool_input.get("subagent_type") or "general-purpose", tool_input.get("description")
    if tool == "Skill" and tool_input.get("skill"):
        return EventKind.SKILL, tool_input["skill"], tool_input.get("args")
    detail = next((tool_input[k] for k in _TOOL_DETAIL_KEYS if isinstance(tool_input.get(k), str)), None)
    return EventKind.TOOL, tool, detail


def _extract_assistant_events(entry: dict, ts: str | None, events: list[Event], tool_names: dict) -> None:
    """One event per tool_use block, plus an `error` event for an API-error
    placeholder reply. Records tool_use ids so a later failing tool_result
    can be named after the tool that failed."""
    if entry.get("isApiErrorMessage"):
        _add_event(events, ts, EventKind.ERROR, _API_ERROR_NAME, entry.get("error"))
    msg_content = entry.get("message", {}).get("content", [])
    if not isinstance(msg_content, list):
        return
    for item in msg_content:
        if isinstance(item, dict) and item.get("type") == "tool_use":
            tool_names[item.get("id")] = item.get("name", "")
            _add_event(events, ts, *_classify_tool_event(item))


def _extract_user_events(entry: dict, ts: str | None, events: list[Event], tool_names: dict) -> None:
    """A real prompt, slash command, or interrupt marker is one event; a
    tool-result entry yields an `error` event per `is_error: true` result.
    Noise, skill bodies and compaction summaries yield nothing (the
    compaction itself is logged from its boundary marker)."""
    classified = text_rules.classify_user_entry(entry)
    content = entry.get("message", {}).get("content", "")
    if classified.kind == text_rules.EntryKind.REAL:
        _add_event(events, ts, EventKind.USER, None, classified.text)
    elif classified.kind == text_rules.EntryKind.SLASH_COMMAND:
        _add_event(events, ts, EventKind.SLASH, classified.slash_name, classified.slash_args)
    elif classified.kind == text_rules.EntryKind.INTERRUPT:
        _add_event(events, ts, EventKind.INTERRUPT, None, text_rules.extract_text_from_content(content))
    elif classified.kind == text_rules.EntryKind.TOOL_RESULT_ONLY:
        for item in content:
            if item.get("is_error") is True:
                detail = text_rules.extract_text_from_content(item.get("content", ""))
                _add_event(events, ts, EventKind.ERROR, tool_names.get(item.get("tool_use_id")), detail)


def _extract_events(entry: dict, events: list[Event], tool_names: dict) -> None:
    """Append this entry's ordered event rows, if any (N7) -- one of `user`,
    `slash`, `interrupt`, `tool`, `skill`, `agent`, `compact`, `error`."""
    entry_type = entry.get("type")
    ts = entry.get("timestamp")
    if entry_type == "assistant":
        _extract_assistant_events(entry, ts, events, tool_names)
    elif entry_type == "user":
        _extract_user_events(entry, ts, events, tool_names)
    elif entry_type == "summary" or (entry_type == "system" and entry.get("subtype") == "compact_boundary"):
        _add_event(events, ts, EventKind.COMPACT, (entry.get("compactMetadata") or {}).get("trigger"))


def _normalize_for_match(text: str) -> str:
    """Lowercase, with curly apostrophes made straight, so a prompt typed
    with a curly apostrophe still matches a configured "that's"."""
    return text.lower().replace("\u2019", "'")


def _is_correction(prompt: str, normalized_patterns: list[str]) -> bool:
    """True when a real user turn contains any correction pattern (N8) --
    a plain substring check, the patterns already normalized."""
    haystack = _normalize_for_match(prompt)
    return any(pattern in haystack for pattern in normalized_patterns)


def _count_friction(events: list[Event], tools: dict) -> tuple[int, int, int]:
    """(interrupts, tool_errors, ask_user_questions) for N8, read off the
    N7 event log and tool tally rather than detected afresh. Sampled
    against real transcripts (Dec 2026): an interrupt is a `user` entry
    starting `[Request interrupted by user` -- a tool result that merely
    quotes that text is not one; a user rejecting a tool call yields an
    `is_error: true` tool result (so a tool error) plus, usually, a separate
    `[Request interrupted by user for tool use]` entry (so an interrupt).
    API-error replies are `error` events too, but not tool errors."""
    interrupts = sum(1 for e in events if e.kind == EventKind.INTERRUPT)
    tool_errors = sum(1 for e in events if e.kind == EventKind.ERROR and e.name != _API_ERROR_NAME)
    return interrupts, tool_errors, tools.get("AskUserQuestion", 0)


def scan_transcript(entries: list[dict], idle_gap_minutes: int, correction_patterns: list[str] = ()) -> TranscriptFacts:
    """Single pass over one session's parsed JSONL entries, producing every
    transcript fact `indexer.py` needs to build a `sessions` row. The caller
    owns file I/O and the one `try` around it; nothing in here catches
    broadly -- a malformed `entry` is the caller's problem, not this
    function's. `correction_patterns` (config, passed in like
    `idle_gap_minutes`) drives the N8 `corrections` count.

    Invariant: `is_streamed_duplicate` is computed by reading
    `seen_message_ids` *before* `_extract_model_usage` mutates that same set.
    A streamed response arrives as several entries sharing one
    `message.id`; the first one seen is the one whose reply text should be
    kept (`_extract_model_usage`'s own dedup is a separate concern -- token
    counting -- that happens to share the same id set).
    """
    user_prompts: list[str] = []
    assistant_texts: list[str] = []
    files: dict = {}
    events: list[Event] = []
    tool_names_by_id: dict = {}
    tools: dict = {}
    agents: dict = {}
    skills: dict = {}
    model_usage: dict = {}
    seen_message_ids: set = set()
    real_user_turns = 0
    message_count = 0
    start_time = None
    end_time = None
    all_timestamps: list[str] = []
    has_compaction = False
    compaction_count = 0
    title = None
    title_display = None
    tags_str = None
    summaries: list[str] = []
    cwd_counts: dict = {}
    version_counts: dict = {}
    entrypoint_counts: dict = {}
    git_branch = None
    corrections = 0
    normalized_patterns = [_normalize_for_match(p) for p in correction_patterns]

    for entry in entries:
        entry_type = entry.get("type")
        branch = _track_session_context(entry, cwd_counts, version_counts, entrypoint_counts)
        if branch:
            git_branch = branch
        timestamp = entry.get("timestamp")
        _extract_events(entry, events, tool_names_by_id)

        if timestamp:
            if start_time is None:
                start_time = timestamp
            end_time = timestamp
            all_timestamps.append(timestamp)

        # Custom title (latest wins)
        if entry_type == "custom-title":
            title_display = entry.get("customTitle", "")
            # Parse ">>> NAME ... [tags]" format
            if title_display.startswith(">>>"):
                parts = title_display.split("......")
                name_part = parts[0].replace(">>>", "").strip()
                title = name_part
                if len(parts) > 1:
                    tag_part = parts[-1].strip().strip("[]<>").strip()
                    if tag_part:
                        tags_str = tag_part

        # Legacy compaction marker (pre-compact_boundary format)
        if entry_type == "summary":
            has_compaction = True
            compaction_count += 1
            summary_text = entry.get("summary", "")
            if summary_text:
                if summary_text.strip().startswith("{"):
                    try:
                        parsed = json.loads(summary_text)
                        clean = parsed.get("title", "") or parsed.get("summary", "") or summary_text
                        summaries.append(clean)
                    except (json.JSONDecodeError, AttributeError):
                        summaries.append(summary_text)
                else:
                    summaries.append(summary_text)

        # Current compaction marker: type:"system", subtype:"compact_boundary"
        # (F3, fixes B4).
        if entry_type == "system" and entry.get("subtype") == "compact_boundary":
            has_compaction = True
            compaction_count += 1

        # Count raw entries (B10: the old, overcounting exchange_count)
        if entry_type in ("user", "assistant"):
            message_count += 1

        if entry_type == "user":
            classified = text_rules.classify_user_entry(entry)
            if classified.kind == text_rules.EntryKind.COMPACTION_SUMMARY:
                summaries.append(classified.text)
            elif classified.kind == text_rules.EntryKind.SLASH_COMMAND:
                real_user_turns += 1
                key = (classified.slash_name, "slash")
                skills[key] = skills.get(key, 0) + 1
                if len(classified.text) > 10:
                    user_prompts.append(classified.text)
            elif classified.kind == text_rules.EntryKind.REAL:
                real_user_turns += 1
                corrections += _is_correction(classified.text, normalized_patterns)
                if len(classified.text) > 10:
                    user_prompts.append(classified.text)

        # Extract tool usage, model/token usage, and reply text
        if entry_type == "assistant":
            msg = entry.get("message", {})
            msg_id = msg.get("id")
            is_streamed_duplicate = bool(msg_id) and msg_id in seen_message_ids
            _extract_tool_usage(entry, tools, agents, skills)
            _extract_model_usage(entry, model_usage, seen_message_ids)
            _extract_file_usage(entry, files, timestamp)
            if not is_streamed_duplicate:
                reply_text = text_rules.extract_text_from_content(msg.get("content", "")).strip()
                if reply_text:
                    assistant_texts.append(reply_text)

    # Auto-generate title if none was set explicitly
    if not title_display and summaries:
        title_display = summaries[0][:80]
        if len(summaries[0]) > 80:
            title_display = summaries[0][:77] + "..."
        title = title_display
    elif not title_display and user_prompts:
        title_display = _pick_title_from_prompts(user_prompts)
        if title_display:
            title = title_display

    # Auto-derive tags from skills/slash-commands used when the old
    # ">>> NAME ...... [tags]" title convention didn't set any explicitly
    # (F7, fixes B7). Explicit title-tags always win.
    if not tags_str and skills:
        tags_str = ", ".join(sorted({name.lstrip("/") for name, _source in skills}))

    duration_minutes = _resolve_duration(start_time, end_time)
    active_minutes, active_days = _compute_activity(all_timestamps, idle_gap_minutes)
    activity_by_day = _compute_activity_by_day(all_timestamps, idle_gap_minutes)
    cwd, cc_version, entrypoint = _resolve_context_counts(cwd_counts, version_counts, entrypoint_counts)
    model, models = _resolve_model(model_usage)
    file_rows = _build_file_rows(files, cwd)
    interrupts, tool_errors, ask_user_questions = _count_friction(events, tools)

    return TranscriptFacts(
        user_prompts=tuple(user_prompts),
        assistant_texts=tuple(assistant_texts),
        summaries=tuple(summaries),
        tools=tools,
        agents=agents,
        skills=skills,
        models=tuple(models),
        model=model,
        files=tuple(file_rows),
        events=tuple(events),
        activity_by_day=activity_by_day,
        active_minutes=active_minutes,
        active_days=active_days,
        real_user_turns=real_user_turns,
        message_count=message_count,
        start_time=start_time,
        end_time=end_time,
        duration_minutes=duration_minutes,
        has_compaction=has_compaction,
        compaction_count=compaction_count,
        title=title,
        title_display=title_display,
        tags=tags_str,
        cwd=cwd,
        git_branch=git_branch,
        cc_version=cc_version,
        entrypoint=entrypoint,
        interrupts=interrupts,
        tool_errors=tool_errors,
        ask_user_questions=ask_user_questions,
        corrections=corrections,
    )
