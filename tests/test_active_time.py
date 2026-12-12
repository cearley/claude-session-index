"""F4: active_minutes excludes idle gaps (fixes B5), active_days counts distinct
local-calendar days with activity."""

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_active_minutes_excludes_the_compaction_idle_gap():
    data = parse("compaction-session")
    # Wall-clock span is ~95 minutes (09:00:00 -> 10:35:05), but ~90 of those
    # minutes are one idle gap around the compaction boundary.
    assert data["duration_minutes"] >= 90
    assert data["active_minutes"] <= 10
    assert data["active_minutes"] < data["duration_minutes"]


def test_active_minutes_counts_closely_spaced_entries():
    data = parse("basic-session")
    # basic-session's entries are all within 15s of each other -- no idle gaps.
    assert data["active_minutes"] == data["duration_minutes"]


def test_active_days_is_present_and_reasonable():
    data = parse("compaction-session")
    # All timestamps are within 95 minutes of each other in UTC; tolerate a
    # local-timezone midnight boundary without pinning to a specific machine's tz.
    assert data["active_days"] in (1, 2)


def test_session_with_no_timestamps_has_zero_activity(tmp_path):
    path = tmp_path / "no-timestamps.jsonl"
    path.write_text('{"type": "user", "message": {"role": "user", "content": "hi there"}}\n')
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    data = idx._parse_session(path)
    assert data["active_minutes"] == 0
    assert data["active_days"] == 0
