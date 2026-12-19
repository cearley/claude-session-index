"""N6: flag automated sessions (fixes G5). `is_automated` is true for a cwd
under /private/tmp or /tmp, an `entrypoint` of `sdk-cli` (verified against
real session files -- see indexer._is_automated_session's docstring),
a session with one or zero cleaned user turns and no files touched, or a
project listed in `exclude_projects` config. Analytics/timesheet/cost/recent
exclude these by default; `--include-automated` shows them (wired up as
those commands land)."""

from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def _is_automated(indexer, path):
    data = indexer._parse_session(path)
    return bool(data["is_automated"])


def test_tmp_cwd_is_flagged_automated(indexer, project_dir):
    path = copy_fixture("tmp-cwd-session", project_dir)
    assert _is_automated(indexer, path) is True


def test_sdk_entrypoint_is_flagged_automated(indexer, project_dir):
    path = copy_fixture("sdk-entrypoint-session", project_dir)
    assert _is_automated(indexer, path) is True


def test_trivial_session_with_no_edits_is_flagged_automated(indexer, project_dir):
    path = copy_fixture("trivial-no-edits-session", project_dir)
    assert _is_automated(indexer, path) is True


def test_a_real_short_session_that_touched_a_file_is_not_automated(indexer, project_dir):
    # basic-session: one real user turn, but it did a Read -- a real look at
    # real code, not an empty or synthetic run.
    path = copy_fixture("basic-session", project_dir)
    assert _is_automated(indexer, path) is False


def test_ordinary_multi_turn_session_is_not_automated(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    assert _is_automated(indexer, path) is False


def test_excluded_project_is_flagged_automated(indexer, project_dir, monkeypatch):
    monkeypatch.setattr(indexer, "exclude_projects", ["demo-project"])
    path = copy_fixture("basic-session", project_dir)
    assert _is_automated(indexer, path) is True


def test_is_automated_is_persisted(indexer, project_dir):
    path = copy_fixture("tmp-cwd-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute("SELECT is_automated FROM sessions WHERE session_id=?", ("tmp-cwd-session",)).fetchone()
    assert row["is_automated"] == 1


def test_recent_excludes_automated_sessions_by_default(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    ids = {r.session.session_id for r in searcher.recent(10)}

    assert ids == {"basic-session"}


def test_recent_include_automated_shows_everything(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    ids = {r.session.session_id for r in searcher.recent(10, include_automated=True)}

    assert ids == {"basic-session", "tmp-cwd-session"}


def test_find_excludes_automated_sessions_by_default(indexer, project_dir):
    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    ids = {r.session.session_id for r in searcher.find(limit=10)}

    assert ids == {"basic-session"}


def test_analytics_overview_excludes_automated_sessions_by_default(indexer, project_dir):
    from session_index.analyzer import analytics

    indexer.index_session(file_path=str(copy_fixture("tmp-cwd-session", project_dir)))
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))

    result = analytics(db_path=indexer.db_path)
    assert result["overview"]["total_sessions"] == 1

    result_all = analytics(db_path=indexer.db_path, include_automated=True)
    assert result_all["overview"]["total_sessions"] == 2
