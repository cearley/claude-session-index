"""Search and session-ID lookup fixes (OpenSpec change fix-search-and-id-lookup):
empty search queries, one shared prefix resolver with an ambiguity error,
`files --session`/`index --session` prefixes, literal `%`/`_` in substring
filters, and `sessions files` with no arguments."""

import sys

import pytest

from session_index import cli
from session_index.search import AmbiguousSessionId, SessionSearch
from tests.conftest import copy_fixture
from tests.test_cli_characterization import FIXTURE_NAMES, run_cli
from tests.test_session_events import write_session


@pytest.fixture
def seeded_db(indexer, project_dir):
    """The characterization suite's six fixtures; `c` prefixes two of them."""
    for name in FIXTURE_NAMES:
        indexer.index_session(file_path=str(copy_fixture(name, project_dir)))
    return indexer.db_path


# -- empty search query --------------------------------------------------------


@pytest.mark.parametrize("query", ["", "   "])
def test_search_empty_query_is_a_usage_error(seeded_db, monkeypatch, capsys, query):
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, seeded_db, ["search", query])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.err == "Search query is empty.\n"
    assert captured.out == ""


def test_search_method_returns_nothing_for_blank_query(seeded_db):
    searcher = SessionSearch(db_path=seeded_db)
    searcher.connect()
    try:
        assert searcher.search("") == []
        assert searcher.search("  \t ") == []
    finally:
        searcher.close()


# -- shared prefix resolution --------------------------------------------------


def _searcher(db_path) -> SessionSearch:
    searcher = SessionSearch(db_path=db_path)
    searcher.connect()
    return searcher


def test_resolve_session_prefix_raises_on_ambiguity(seeded_db):
    searcher = _searcher(seeded_db)
    try:
        with pytest.raises(AmbiguousSessionId) as exc:
            searcher.resolve_session_prefix("c")
    finally:
        searcher.close()
    assert exc.value.prefix == "c"
    assert exc.value.matches == ["compaction-session", "custom-title-session"]
    assert str(exc.value) == "Ambiguous session ID 'c' matches 2 sessions: compaction-session, custom-title-session"


def test_ambiguous_message_lists_at_most_five_ids():
    err = AmbiguousSessionId("a", [f"a{i}" for i in range(7)])
    assert str(err) == "Ambiguous session ID 'a' matches 7 sessions: a0, a1, a2, a3, a4, ..."


AMBIGUOUS_ERR = "Ambiguous session ID 'c' matches 2 sessions: compaction-session, custom-title-session\n"


def test_topics_ambiguous_prefix_lists_candidates(seeded_db, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, seeded_db, ["topics", "c"])
    assert exc.value.code == 1
    assert capsys.readouterr().err == AMBIGUOUS_ERR


def test_context_ambiguous_prefix_lists_candidates(seeded_db, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, seeded_db, ["context", "c"])
    assert exc.value.code == 1
    assert capsys.readouterr().err == AMBIGUOUS_ERR


def test_context_accepts_a_prefix(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["context", "compacti"])
    assert "→ claude --resume compaction-session" in capsys.readouterr().out


@pytest.mark.parametrize("prefix", ["%", "c_"])
def test_prefix_wildcards_are_literal(seeded_db, prefix):
    searcher = _searcher(seeded_db)
    try:
        assert searcher.resolve_session_prefix(prefix) is None
    finally:
        searcher.close()


def test_files_session_accepts_a_prefix(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["files", "--session", "files-touched-session"])
    full = capsys.readouterr().out
    run_cli(monkeypatch, seeded_db, ["files", "--session", "files-to"])
    assert capsys.readouterr().out == full
    assert "📄 Files touched in files-to" in full


def _run_index(monkeypatch, indexer, projects_root, session_arg):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sessions",
            "--db-path",
            str(indexer.db_path),
            "--projects-dir",
            str(projects_root),
            "index",
            "--session",
            session_arg,
        ],
    )
    cli.main()


def test_index_session_accepts_a_prefix(indexer, project_dir, projects_root, monkeypatch, capsys):
    # One row already indexed, so ensure_indexed's first-run backfill doesn't run.
    indexer.index_session(file_path=str(copy_fixture("compaction-session", project_dir)))
    copy_fixture("basic-session", project_dir)

    _run_index(monkeypatch, indexer, projects_root, "basic-se")
    assert capsys.readouterr().out == "Indexed: basic-se\n"
    row = indexer.conn.execute("SELECT 1 FROM sessions WHERE session_id = 'basic-session'").fetchone()
    assert row is not None


def test_index_session_ambiguous_prefix_fails(indexer, project_dir, projects_root, monkeypatch, capsys):
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))
    copy_fixture("compaction-session", project_dir)
    copy_fixture("correction-session", project_dir)

    with pytest.raises(SystemExit) as exc:
        _run_index(monkeypatch, indexer, projects_root, "co")
    assert exc.value.code == 1
    assert capsys.readouterr().err == (
        "Ambiguous session ID 'co' matches 2 sessions: compaction-session, correction-session\n"
    )
    count = indexer.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    assert count == 1


# -- literal substring matching ------------------------------------------------


@pytest.mark.parametrize("substring", ["%", "setup_memory"])
def test_files_substring_wildcards_are_literal(seeded_db, monkeypatch, capsys, substring):
    run_cli(monkeypatch, seeded_db, ["files", substring])
    assert capsys.readouterr().out == "No matching files.\n"


def test_find_file_wildcards_are_literal(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["find", "--file", "setup_memory"])
    assert capsys.readouterr().out == "No sessions match those filters.\n"


def test_audit_match_underscore_is_literal(indexer, project_dir):
    indexer.index_session(file_path=str(write_session(project_dir, "lookalike", ["mcp__other__bmXsearch"])))
    searcher = _searcher(indexer.db_path)
    try:
        listed = {r["session_id"] for r in searcher.first_tool_audit("bm_search")}
    finally:
        searcher.close()
    assert listed == {"lookalike"}


# -- files with no arguments ---------------------------------------------------


def test_files_without_arguments_is_a_usage_error(seeded_db, monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, seeded_db, ["files"])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.err == "Give a path substring or --session <ID>.\n"
    assert captured.out == ""


def test_index_session_full_length_id_is_not_a_prefix(indexer, project_dir):
    """A 36+ char ID is used as given (as in resolve_session_id): it must not
    fall back to a filename-prefix match, so SessionEnd's full-ID re-index
    can never pick up a different transcript."""
    full_id = "a" * 36
    write_session(project_dir, full_id + "-other", ["Read"])
    assert indexer.index_session(session_id=full_id) is False


def test_standalone_indexer_ambiguous_prefix_exits_cleanly(indexer, project_dir, projects_root, monkeypatch, capsys):
    """The `session-index --index` entry point reports the ambiguity, no traceback."""
    from session_index import indexer as indexer_module

    copy_fixture("compaction-session", project_dir)
    copy_fixture("correction-session", project_dir)
    monkeypatch.setattr(
        sys,
        "argv",
        ["session-index", "--db-path", str(indexer.db_path), "--projects-dir", str(projects_root), "--index", "co"],
    )
    with pytest.raises(SystemExit) as exc:
        indexer_module.main()
    assert exc.value.code == 1
    assert capsys.readouterr().err == (
        "Ambiguous session ID 'co' matches 2 sessions: compaction-session, correction-session\n"
    )


def test_exact_id_wins_over_a_longer_id_it_prefixes(indexer, project_dir):
    """`basic-session` is a whole ID and also a prefix of `basic-session-2`;
    the exact match wins, as it does for `index --session`."""
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))
    second = project_dir / "basic-session-2.jsonl"
    second.write_text((project_dir / "basic-session.jsonl").read_text())
    indexer.index_session(file_path=str(second))

    searcher = _searcher(indexer.db_path)
    try:
        assert searcher.resolve_session_prefix("basic-session") == "basic-session"
        with pytest.raises(AmbiguousSessionId):
            searcher.resolve_session_prefix("basic-se")
    finally:
        searcher.close()
