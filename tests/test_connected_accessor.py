"""Using a searcher or indexer before connect() raises a RuntimeError that names connect() (A0b, D6)."""

import pytest

from session_index.indexer import SessionIndexer
from session_index.search import SessionSearch


@pytest.fixture(autouse=True)
def _empty_projects(tmp_path, monkeypatch):
    empty = tmp_path / "no-projects"
    empty.mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(empty))


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.recent(5),
        lambda s: s.stats(),
        lambda s: s.search("anything"),
        lambda s: s.find(),
        lambda s: s.topics("abc"),
    ],
)
def test_searcher_before_connect_names_connect(tmp_path, call):
    searcher = SessionSearch(db_path=tmp_path / "sessions.db")
    with pytest.raises(RuntimeError, match=r"SessionSearch is not connected; call connect\(\) first"):
        call(searcher)


@pytest.mark.parametrize(
    "call",
    [
        lambda i: i.get_stats(),
        lambda i: i.add_topic("abc", "a topic", "hook"),
    ],
)
def test_indexer_before_connect_names_connect(tmp_path, call):
    indexer = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=[tmp_path / "no-projects"])
    with pytest.raises(RuntimeError, match=r"SessionIndexer is not connected; call connect\(\) first"):
        call(indexer)


def test_indexer_after_close_names_connect(tmp_path):
    indexer = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=[tmp_path / "no-projects"])
    indexer.connect()
    indexer.close()
    with pytest.raises(RuntimeError, match=r"call connect\(\) first"):
        indexer.get_stats()


def test_connected_searcher_works(tmp_path):
    indexer = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=[tmp_path / "no-projects"])
    indexer.connect()
    indexer.close()
    searcher = SessionSearch(db_path=tmp_path / "sessions.db")
    searcher.connect()
    try:
        assert searcher.recent(5) == []
    finally:
        searcher.close()


def test_searcher_after_close_names_connect(tmp_path):
    indexer = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=[tmp_path / "no-projects"])
    indexer.connect()
    indexer.close()
    searcher = SessionSearch(db_path=tmp_path / "sessions.db")
    searcher.connect()
    searcher.close()
    with pytest.raises(RuntimeError, match=r"call connect\(\) first"):
        searcher.recent(5)
