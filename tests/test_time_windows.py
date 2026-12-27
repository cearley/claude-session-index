"""Time-window fixes (OpenSpec change unify-time-windows): UTC cutoffs, every
period filter tests a session's last activity, --days must be >= 1, period
flags are exclusive, and activity --by is validated."""

import json
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from session_index import cli


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def write_spanning_session(project_dir, session_id, start: datetime, end: datetime):
    """A non-automated session (two real prompts) with token usage, starting at
    `start` and last active at `end` (both UTC)."""
    entries = [
        {"type": "user", "timestamp": _ts(start), "message": {"content": "First real prompt for the window test"}},
        {
            "type": "assistant",
            "timestamp": _ts(start + timedelta(minutes=1)),
            "message": {
                "id": "m1",
                "model": "claude-test",
                "content": [{"type": "text", "text": "A reply."}],
                "usage": {"input_tokens": 100, "output_tokens": 10},
            },
        },
        {"type": "user", "timestamp": _ts(end), "message": {"content": "Second real prompt, days later"}},
    ]
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def run(monkeypatch, db_path, args):
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db_path), *args])
    cli.main()


NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def no_real_transcripts(tmp_path, monkeypatch):
    """An empty DB triggers the first-run backfill; keep it off the real
    ~/.claude*/projects by pointing the default projects dirs at nothing."""
    empty = tmp_path / "no-projects"
    empty.mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(empty))


# -- --days must be >= 1 -------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        ["cost", "--days", "0"],
        ["friction", "--days", "0"],
        ["report", "memory", "--days", "0"],
        ["find", "--days", "0"],
        ["cost", "--days", "-3"],
    ],
)
def test_days_below_one_is_a_usage_error(indexer, monkeypatch, capsys, args):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, indexer.db_path, args)
    assert exc.value.code == 2
    assert "must be at least 1" in capsys.readouterr().err


# -- last activity, not start time ---------------------------------------------


@pytest.fixture
def long_session_db(indexer, project_dir):
    """Started 10 days ago, last active 2 days ago."""
    path = write_spanning_session(project_dir, "long-runner", NOW - timedelta(days=10), NOW - timedelta(days=2))
    indexer.index_session(file_path=str(path))
    return indexer.db_path


def test_find_week_counts_a_session_active_this_week(long_session_db, monkeypatch, capsys):
    run(monkeypatch, long_session_db, ["find", "--week"])
    assert "long-run" in capsys.readouterr().out


def test_find_days_counts_a_session_active_in_the_window(long_session_db, monkeypatch, capsys):
    run(monkeypatch, long_session_db, ["find", "--days", "3"])
    assert "long-run" in capsys.readouterr().out


def test_cost_week_counts_a_session_active_this_week(long_session_db, monkeypatch, capsys):
    run(monkeypatch, long_session_db, ["cost", "--week"])
    assert "claude-test" in capsys.readouterr().out


def test_friction_days_counts_a_session_active_in_the_window(long_session_db, monkeypatch, capsys):
    run(monkeypatch, long_session_db, ["friction", "--days", "7"])
    assert "No sessions in range." not in capsys.readouterr().out


def test_analytics_week_counts_a_session_active_this_week(long_session_db, monkeypatch, capsys):
    run(monkeypatch, long_session_db, ["analytics", "--week"])
    assert "📊 1 sessions" in capsys.readouterr().out


# -- UTC cutoffs ---------------------------------------------------------------


@pytest.fixture
def pacific_time():
    """Local time 8 hours behind UTC, where a naive-local cutoff reaches back
    8 hours too far. Uses its own MonkeyPatch so restoring TZ doesn't undo
    the test's other patches."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TZ", "America/Los_Angeles")
        time.tzset()
        yield
    time.tzset()


def test_week_cutoff_is_utc_not_local(pacific_time, indexer, project_dir, monkeypatch, capsys):
    # Last active 7 days + 3 hours ago: outside a 7-day window by 3 hours.
    last = NOW - timedelta(days=7, hours=3)
    path = write_spanning_session(project_dir, "just-outside", last - timedelta(minutes=10), last)
    indexer.index_session(file_path=str(path))

    run(monkeypatch, indexer.db_path, ["find", "--week"])
    assert "just-out" not in capsys.readouterr().out
    run(monkeypatch, indexer.db_path, ["analytics", "--week"])
    assert "📊 0 sessions" in capsys.readouterr().out


# -- flag validation -----------------------------------------------------------


def test_analytics_week_and_month_are_exclusive(indexer, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, indexer.db_path, ["analytics", "--week", "--month"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_find_week_and_days_are_exclusive(indexer, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, indexer.db_path, ["find", "--week", "--days", "3"])
    assert exc.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


@pytest.mark.parametrize("by", ["bogus", "day,bogus", "", "day,day"])
def test_activity_by_rejects_unknown_groupings(indexer, monkeypatch, capsys, by):
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, indexer.db_path, ["activity", "--by", by])
    assert exc.value.code == 2
    assert "day, project" in capsys.readouterr().err


@pytest.mark.parametrize("by", ["day", "project", "day,project", "project,day"])
def test_activity_by_accepts_valid_groupings(long_session_db, monkeypatch, capsys, by):
    run(monkeypatch, long_session_db, ["activity", "--by", by])
    assert "No activity in range." not in capsys.readouterr().out


# -- activity date ranges (previously untested) --------------------------------


def _local_day(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).date().isoformat()


def test_activity_from_to_is_inclusive(indexer, project_dir, monkeypatch, capsys):
    start = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=3)
    path = write_spanning_session(project_dir, "midday", start.astimezone(timezone.utc), start.astimezone(timezone.utc))
    indexer.index_session(file_path=str(path))
    day = start.date().isoformat()

    run(monkeypatch, indexer.db_path, ["activity", "--from", day, "--to", day])
    assert day in capsys.readouterr().out
    run(monkeypatch, indexer.db_path, ["activity", "--from", _local_day(2)])
    assert capsys.readouterr().out == "No activity in range.\n"


def test_activity_last_week_is_the_seven_days_before_this_week(indexer, project_dir, monkeypatch, capsys):
    ten_days_ago = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0) - timedelta(days=10)
    utc = ten_days_ago.astimezone(timezone.utc)
    indexer.index_session(file_path=str(write_spanning_session(project_dir, "older", utc, utc + timedelta(minutes=5))))

    run(monkeypatch, indexer.db_path, ["activity", "--last-week"])
    assert ten_days_ago.date().isoformat() in capsys.readouterr().out
    run(monkeypatch, indexer.db_path, ["activity", "--week"])
    assert capsys.readouterr().out == "No activity in range.\n"
