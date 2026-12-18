"""N5: SessionSearch.activity() groups active minutes by local day and/or
project, carrying session_ids as evidence. Automated sessions are excluded
by default, matching recent/find/analytics."""

import sys

from session_index import cli
from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def test_activity_by_day_includes_evidence_session_ids(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by="day")

    assert len(rows) == 1
    assert rows[0]["session_ids"] == "basic-session"
    assert rows[0]["active_minutes"] >= 0
    assert rows[0]["session_count"] == 1


def test_activity_excludes_automated_sessions_by_default(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by="day")

    all_ids = {sid for r in rows for sid in r["session_ids"].split(",")}
    assert all_ids == {"basic-session"}


def test_activity_include_automated_shows_everything(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by="day", include_automated=True)

    all_ids = {sid for r in rows for sid in r["session_ids"].split(",")}
    assert all_ids == {"basic-session", "tmp-cwd-session"}


def test_activity_by_project_groups_across_days(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    rows = searcher.activity(by="project")

    assert len(rows) == 1
    assert "project" in rows[0]
    assert "day" not in rows[0]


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
