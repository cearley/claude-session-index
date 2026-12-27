"""F4: active_minutes excludes idle gaps (fixes B5), active_days counts distinct
local-calendar days with activity."""

from session_index.parsing import scan_transcript
from tests.conftest import fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def parse(session_id: str):
    return scan_transcript(read_entries(fixture_path(session_id)), IDLE_GAP_MINUTES)


def test_active_minutes_excludes_the_compaction_idle_gap():
    facts = parse("compaction-session")
    # Wall-clock span is ~95 minutes (09:00:00 -> 10:35:05), but ~90 of those
    # minutes are one idle gap around the compaction boundary.
    assert facts.duration_minutes >= 90
    assert facts.active_minutes <= 10
    assert facts.active_minutes < facts.duration_minutes


def test_active_minutes_counts_closely_spaced_entries():
    facts = parse("basic-session")
    # basic-session's entries are all within 15s of each other -- no idle gaps.
    assert facts.active_minutes == facts.duration_minutes


def test_active_days_is_present_and_reasonable():
    facts = parse("compaction-session")
    # All timestamps are within 95 minutes of each other in UTC; tolerate a
    # local-timezone midnight boundary without pinning to a specific machine's tz.
    assert facts.active_days in (1, 2)


def test_session_with_no_timestamps_has_zero_activity(tmp_path):
    path = tmp_path / "no-timestamps.jsonl"
    path.write_text('{"type": "user", "message": {"role": "user", "content": "hi there"}}\n')
    facts = scan_transcript(read_entries(path), IDLE_GAP_MINUTES)
    assert facts.active_minutes == 0
    assert facts.active_days == 0
