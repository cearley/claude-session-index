"""N5 (renamed from the roadmap's "timesheet" to stay neutral -- not every
user of this fork bills a client): active time split by local calendar day.
New snapshot table session_activity(session_id, local_date, active_minutes).
A gap that crosses local midnight is split proportionally between the two
days, so a session's active minutes are attributed to the day they actually
happened on."""

from datetime import datetime, timezone

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def test_split_gap_within_one_day_goes_entirely_to_that_day():
    start = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 1, 10, 10, tzinfo=timezone.utc)
    result = SessionIndexer._split_gap_across_days(start, end)
    assert result == {start.date(): 600.0}


def test_split_gap_crossing_midnight_is_split_proportionally():
    start = datetime(2026, 5, 1, 23, 55, tzinfo=timezone.utc)
    end = datetime(2026, 5, 2, 0, 5, tzinfo=timezone.utc)
    result = SessionIndexer._split_gap_across_days(start, end)
    assert result[start.date()] == 300.0
    assert result[end.date()] == 300.0


def test_split_gap_spanning_multiple_full_days():
    start = datetime(2026, 5, 1, 23, 0, tzinfo=timezone.utc)
    end = datetime(2026, 5, 3, 1, 0, tzinfo=timezone.utc)
    result = SessionIndexer._split_gap_across_days(start, end)
    assert len(result) == 3
    assert result[start.date()] == 3600.0
    assert result[end.date()] == 3600.0


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_activity_by_day_minutes_sum_to_active_minutes():
    data = parse("compaction-session")
    assert sum(data["activity_by_day"].values()) == data["active_minutes"]


def test_single_tight_session_has_exactly_one_day_bucket():
    # basic-session's entries are all within 15s -- can't straddle midnight.
    data = parse("basic-session")
    assert len(data["activity_by_day"]) == 1
    assert sum(data["activity_by_day"].values()) == data["active_minutes"]


def test_session_with_no_timestamps_has_empty_activity_by_day(tmp_path):
    path = tmp_path / "no-timestamps.jsonl"
    path.write_text('{"type": "user", "message": {"role": "user", "content": "hi there"}}\n')
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    data = idx._parse_session(path)
    assert data["activity_by_day"] == {}
