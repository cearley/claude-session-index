"""N5: SessionSearch.activity() groups active minutes by local day and/or
project, carrying session_ids as evidence. Automated sessions are excluded
by default, matching recent/find/analytics."""

import sys

from session_index import cli
from session_index.records import ActivityDim
from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def test_activity_by_day_includes_evidence_session_ids(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by=(ActivityDim.DAY,))

    assert len(rows) == 1
    assert rows[0].session_ids == "basic-session"
    assert rows[0].active_minutes >= 0
    assert rows[0].session_count == 1


def test_activity_excludes_automated_sessions_by_default(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by=(ActivityDim.DAY,))

    all_ids = {sid for r in rows for sid in r.session_ids.split(",")}
    assert all_ids == {"basic-session"}


def test_activity_include_automated_shows_everything(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by=(ActivityDim.DAY,), include_automated=True)

    all_ids = {sid for r in rows for sid in r.session_ids.split(",")}
    assert all_ids == {"basic-session", "tmp-cwd-session"}


def test_activity_by_project_groups_across_days(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by=(ActivityDim.PROJECT,))

    assert len(rows) == 1
    assert rows[0].project is not None
    assert rows[0].day is None


def test_cli_activity_dash_project_filters_by_cwds_project(indexer, project_dir, monkeypatch, capsys):
    """`sessions activity --project .` must resolve the current directory's
    project and filter to it (_cmd_activity has to forward args.project_id,
    same as every other _cmd_x that supports --project .; a prior version
    silently dropped it and --project . was a no-op)."""
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))

    monkeypatch.setattr("os.getcwd", lambda: "/Users/testuser/work/demo-project")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sessions",
            "--db-path",
            str(indexer.db_path),
            "activity",
            "--project",
            ".",
            "--by",
            "project",
            "--include-automated",
        ],
    )
    cli.main()
    out = capsys.readouterr().out
    assert "(1 sessions)" in out
    assert "plugin" not in out
    assert "demo project" in out  # projects.name, not the raw folder


def _two_days_inserted_late_first(conn):
    """One project, two sessions on two days, inserted later day first, so
    rowid order and local_date order disagree."""
    for sid, day in (("late", "2026-12-10"), ("early", "2026-12-01")):
        conn.execute(
            "INSERT INTO sessions (session_id, file_path, file_hash, indexed_at, project_name, start_time)"
            " VALUES (?, ?, '', '', 'p', ?)",
            (sid, f"/x/{sid}.jsonl", f"{day}T10:00:00Z"),
        )
        conn.execute(
            "INSERT INTO session_activity (session_id, local_date, active_minutes) VALUES (?, ?, 5)", (sid, day)
        )


def test_activity_date_range_uses_the_date_index(indexer):
    """A start/end bound is a range search on idx_activity_date, not a scan
    of every activity row (and so keeps the order the lists come out in)."""
    _two_days_inserted_late_first(indexer.conn)
    searcher = SessionSearch(db_path=indexer.db_path)
    plans = []

    class Spy:
        def execute(self, sql, params=()):
            if "session_activity" in sql:
                plans.extend(r[3] for r in indexer.conn.execute(f"EXPLAIN QUERY PLAN {sql}", params))
            return indexer.conn.execute(sql, params)

    searcher.conn = Spy()  # pyright: ignore[reportAttributeAccessIssue] -- records each plan
    for start, end in (("2026-11-01", ""), ("", "2026-12-31"), ("2026-11-01", "2026-12-31")):  # "" is unset
        plans.clear()
        searcher.activity(by=(ActivityDim.PROJECT,), start=start, end=end, include_automated=True)
        assert any(p.startswith("SEARCH sa USING INDEX idx_activity_date") for p in plans), (start, end, plans)


def test_activity_with_a_range_lists_sessions_in_date_order(indexer):
    _two_days_inserted_late_first(indexer.conn)
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by=(ActivityDim.PROJECT,), start="2026-11-01", end="2026-12-31", include_automated=True)
    assert rows[0].session_ids == "early,late"
