"""SessionSearch.resolve_session_prefix / session_header (Step 1 of the P0
refactor): the two raw SQL lookups `cli.py`'s `topics` branch used to run
inline, moved here so every `_cmd_*` handler can call one query method
instead of reaching into `searcher.conn` directly."""

from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def test_resolve_session_prefix_matches_a_short_prefix(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    assert searcher.resolve_session_prefix("compacti") == "compaction-session"


def test_resolve_session_prefix_returns_none_when_no_match(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    assert searcher.resolve_session_prefix("zzznotasession") is None


def test_resolve_session_prefix_passes_through_full_length_ids_unchecked(indexer, project_dir):
    """A 36+ char id is returned as-is, with no existence check -- matches
    the original inline behavior (only ids shorter than a UUID were ever
    looked up by prefix)."""
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    full_id = "a" * 36
    assert searcher.resolve_session_prefix(full_id) == full_id


def test_session_header_returns_title_start_and_project(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    header = searcher.session_header("compaction-session")

    assert header is not None
    assert header.title_display is not None
    assert header.title_display.startswith("This session is being continued")
    assert header.start_time == "2026-02-01T09:00:00.000Z"
    assert header.project_name == "-Users-testuser-work-demo-project"


def test_session_header_returns_none_for_unknown_session(indexer, project_dir):
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    assert searcher.session_header("zzznotasession") is None
