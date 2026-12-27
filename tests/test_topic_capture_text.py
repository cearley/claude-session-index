"""F1 integration: topic_capture.py's tail-reader uses session_index.text the same
way the indexer does, so a message like '<system-reminder>...</system-reminder>\\nreal
text' yields the real text as a topic candidate instead of being discarded whole."""

from session_index import topic_capture
from tests.conftest import fixture_path


def test_system_reminder_wrapped_message_still_yields_real_text():
    messages = topic_capture.extract_recent_user_messages(fixture_path("noise-session"), count=10)
    assert any("error logs for yesterday" in m for m in messages)
    assert not any("<system-reminder>" in m for m in messages)


def test_caveat_only_message_is_skipped_entirely():
    messages = topic_capture.extract_recent_user_messages(fixture_path("noise-session"), count=10)
    assert not any("local-command-caveat" in m or m.strip() == "ok" for m in messages)


def test_skill_body_message_is_skipped():
    messages = topic_capture.extract_recent_user_messages(fixture_path("noise-session"), count=10)
    assert not any("Base directory for this skill" in m for m in messages)


def test_interrupt_message_is_skipped():
    messages = topic_capture.extract_recent_user_messages(fixture_path("noise-session"), count=10)
    assert not any("Request interrupted" in m for m in messages)


def test_real_final_message_is_included():
    messages = topic_capture.extract_recent_user_messages(fixture_path("noise-session"), count=10)
    assert any("nightly job failing on Tuesdays" in m for m in messages)


def test_compaction_summary_entry_is_not_treated_as_a_recent_message():
    messages = topic_capture.extract_recent_user_messages(fixture_path("compaction-session"), count=10)
    assert not any("This session is being continued" in m for m in messages)


def test_tool_result_only_entries_excluded():
    # basic-session has two tool_result-only user entries interleaved with real ones.
    messages = topic_capture.extract_recent_user_messages(fixture_path("basic-session"), count=10)
    for m in messages:
        entry_has_tool_result_marker = "tool_use_id" in m or "is_error" in m
        assert not entry_has_tool_result_marker
