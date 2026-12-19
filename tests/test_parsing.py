"""Direct unit tests for session_index/parsing.py (Step 2, Commit B of the P0
refactor) -- new tests of the extracted module's own functions, not moved
from indexer.py's test suite (that's Commit C)."""

from datetime import datetime, timezone

from session_index.parsing import (
    TranscriptFacts,
    _pick_title_from_prompts,
    _resolve_model,
    _split_gap_across_days,
    scan_transcript,
)
from session_index.records import ModelUsage


def _user(text, ts=None):
    entry = {"type": "user", "message": {"role": "user", "content": text}}
    if ts:
        entry["timestamp"] = ts
    return entry


def _assistant(text, ts=None, msg_id="msg_1", model="claude-sonnet-5-20261001", tool_uses=None):
    content = list(tool_uses or [])
    if text is not None:
        content.append({"type": "text", "text": text})
    entry = {
        "type": "assistant",
        "message": {
            "id": msg_id,
            "role": "assistant",
            "model": model,
            "content": content,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        },
    }
    if ts:
        entry["timestamp"] = ts
    return entry


def test_scan_transcript_on_empty_entries_returns_zeroed_facts():
    facts = scan_transcript([], idle_gap_minutes=15)
    assert isinstance(facts, TranscriptFacts)
    assert facts.user_prompts == ()
    assert facts.tools == {}
    assert facts.real_user_turns == 0
    assert facts.start_time is None
    assert facts.activity_by_day == {}


def test_scan_transcript_counts_real_user_turns_and_prompts():
    entries = [
        _user("Please refactor the auth module end to end.", ts="2026-05-01T10:00:00.000Z"),
        _assistant("Sure, starting now.", ts="2026-05-01T10:00:05.000Z"),
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert facts.real_user_turns == 1
    assert facts.user_prompts == ("Please refactor the auth module end to end.",)
    assert facts.assistant_texts == ("Sure, starting now.",)
    assert facts.start_time == "2026-05-01T10:00:00.000Z"
    assert facts.end_time == "2026-05-01T10:00:05.000Z"


def test_scan_transcript_extracts_tool_agent_and_skill_usage():
    entries = [
        _assistant(
            None,
            ts="2026-05-01T10:00:00.000Z",
            tool_uses=[
                {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/a.py"}},
                {"type": "tool_use", "id": "t2", "name": "Agent", "input": {"subagent_type": "reviewer"}},
                {"type": "tool_use", "id": "t3", "name": "Skill", "input": {"skill": "ship"}},
            ],
        ),
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert facts.tools == {"Read": 1, "Agent": 1, "Skill": 1}
    assert facts.agents == {"reviewer": 1}
    assert facts.skills == {("ship", "tool"): 1}
    assert facts.files[0].path == "/a.py"
    assert facts.files[0].op == "Read"


def test_scan_transcript_dedupes_streamed_model_usage_by_message_id():
    entries = [
        _assistant("partial", msg_id="msg_dup", ts="2026-05-01T10:00:00.000Z"),
        _assistant("final answer", msg_id="msg_dup", ts="2026-05-01T10:00:01.000Z"),
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    # Only the first chunk's reply text is kept; the model-usage tally for
    # that message.id isn't double-counted either.
    assert facts.assistant_texts == ("partial",)
    assert facts.models == (
        ModelUsage(
            model="claude-sonnet-5-20261001",
            messages=1,
            input_tokens=10,
            output_tokens=5,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        ),
    )


def test_scan_transcript_detects_compact_boundary_compaction():
    entries = [{"type": "system", "subtype": "compact_boundary", "timestamp": "2026-05-01T10:00:00.000Z"}]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert facts.has_compaction is True
    assert facts.compaction_count == 1


def test_scan_transcript_derives_title_from_summary_when_no_custom_title():
    entries = [
        {
            "type": "user",
            "timestamp": "2026-05-01T10:00:00.000Z",
            "isCompactSummary": True,
            "message": {
                "role": "user",
                "content": "Summary: refactored the auth module end to end.",
            },
        },
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert facts.summaries == ("Summary: refactored the auth module end to end.",)
    assert facts.title_display == facts.summaries[0][:80]


def test_scan_transcript_auto_derives_tags_from_skills_used():
    entries = [
        _user("<command-name>ship</command-name>\n<command-args></command-args>", ts="2026-05-01T10:00:00.000Z"),
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert facts.tags == "ship"


def test_scan_transcript_computes_activity_by_day_with_the_given_idle_gap():
    entries = [
        _user("start", ts="2026-05-01T10:00:00.000Z"),
        _assistant("ok", ts="2026-05-01T10:10:00.000Z"),
    ]
    facts = scan_transcript(entries, idle_gap_minutes=5)
    # The 10-minute gap exceeds a 5-minute idle threshold, so no active time
    # is counted at all.
    assert facts.activity_by_day == {}
    assert facts.active_minutes == 0

    facts_wide_gap = scan_transcript(entries, idle_gap_minutes=15)
    assert sum(facts_wide_gap.activity_by_day.values()) == facts_wide_gap.active_minutes
    assert facts_wide_gap.active_minutes == 10


def test_split_gap_across_days_within_one_day():
    start = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 1, 10, 10, tzinfo=timezone.utc)
    assert _split_gap_across_days(start, end) == {start.date(): 600.0}


def test_resolve_model_prefers_non_synthetic_model_by_message_count():
    model_usage = {
        "<synthetic>": {
            "messages": 5,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
        "claude-sonnet-5-20261001": {
            "messages": 1,
            "input_tokens": 1,
            "output_tokens": 1,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        },
    }
    model, models = _resolve_model(model_usage)
    assert model == "claude-sonnet-5-20261001"
    assert len(models) == 2


def test_resolve_model_falls_back_to_synthetic_when_nothing_real_seen():
    model_usage = {
        "<synthetic>": {
            "messages": 3,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
    }
    model, _models = _resolve_model(model_usage)
    assert model == "<synthetic>"


def test_pick_title_from_prompts_skips_system_noise():
    prompts = ["# Curation Data", "You are a helpful agent", "Please fix the login bug end to end."]
    assert _pick_title_from_prompts(prompts) == "Please fix the login bug end to end."


def test_pick_title_from_prompts_returns_none_when_all_prompts_are_noise():
    prompts = ["# Curation Data", "You are a helpful agent"]
    assert _pick_title_from_prompts(prompts) is None
