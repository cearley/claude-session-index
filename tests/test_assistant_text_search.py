"""N1: Claude's replies and compaction summaries are indexed for full-text search,
not just user prompts (fixes G1, serves UC1). session_content now carries one row
per (session_id, role) -- role in {"user", "assistant", "summary"} -- so a search can
be scoped with --mine/--claude or left to search everything."""

from session_index.search import SessionSearch
from tests.conftest import copy_fixture, fixture_path


def parse(indexer, name, project_dir):
    path = copy_fixture(name, project_dir)
    return indexer._parse_session(path)


def test_assistant_text_is_extracted_excluding_tool_use_blocks(indexer, project_dir):
    data = parse(indexer, "assistant-options-session", project_dir)

    assistant_text = data.snapshots.fts_assistant_content
    assert "Option A (code modification)" in assistant_text
    assert "Option B (payload change)" in assistant_text
    assert "Fulcrum schema change" in assistant_text
    # The tool_use block's command must not leak into the indexed reply text.
    assert "grep -r webhook" not in assistant_text


def test_duplicate_streamed_assistant_chunks_are_not_indexed_twice(indexer, project_dir):
    # msg_opt1 appears twice in the fixture (a streamed duplicate, same message.id).
    data = parse(indexer, "assistant-options-session", project_dir)

    assistant_text = data.snapshots.fts_assistant_content
    assert assistant_text.count("Option A (code modification)") == 1


def test_compaction_summary_text_is_collected_for_the_summary_role(indexer, project_dir):
    data = parse(indexer, "legacy-summary-session", project_dir)

    # Matches whatever classify-and-pick-the-clean-text already resolves to for
    # topics (F3): title wins over the longer summary field when both are present.
    assert "Legacy compaction summary" in data.snapshots.fts_summary_content


def test_session_content_has_one_row_per_role(indexer, project_dir):
    path = copy_fixture("assistant-options-session", project_dir)
    indexer.index_session(file_path=str(path))

    rows = indexer.conn.execute(
        "SELECT role FROM session_content WHERE session_id=? ORDER BY role",
        ("assistant-options-session",),
    ).fetchall()
    roles = {r["role"] for r in rows}
    assert roles == {"user", "assistant"}


def test_search_with_no_flags_finds_a_match_in_assistant_text(indexer, project_dir):
    path = copy_fixture("assistant-options-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    # The fixture has one real prompt, so it's flagged automated (near-empty).
    results = searcher.search('"payload change" "schema change"', include_automated=True)

    assert len(results) == 1
    assert results[0].session.session_id == "assistant-options-session"
    assert results[0].matched_in == "assistant"


def test_mine_flag_limits_to_user_text(indexer, project_dir):
    path = copy_fixture("assistant-options-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn

    # "payload change" only appears in Claude's reply, not the user's prompt.
    # The fixture has one real prompt, so it's flagged automated (near-empty).
    assert searcher.search("payload change", mine=True, include_automated=True) == []
    assert len(searcher.search("payload change", claude=True, include_automated=True)) == 1


def test_claude_flag_excludes_user_only_matches(indexer, project_dir):
    path = copy_fixture("assistant-options-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn

    # "should we handle" only appears in the user's own prompt (the assistant
    # text separately contains "webhook" and "mismatch" as unrelated words, so
    # a query sharing both of those would match both roles).
    # The fixture has one real prompt, so it's flagged automated (near-empty).
    assert searcher.search("should we handle", claude=True, include_automated=True) == []
    assert len(searcher.search("should we handle", mine=True, include_automated=True)) == 1


def test_a_session_with_no_assistant_text_only_has_a_user_row(indexer, project_dir):
    # missing-subagent-type-session.jsonl's only assistant entry is a bare tool_use
    # (no text block) -- there's nothing real to index under the assistant role.
    path = copy_fixture("missing-subagent-type-session", project_dir)
    indexer.index_session(file_path=str(path))

    rows = indexer.conn.execute(
        "SELECT role FROM session_content WHERE session_id=?",
        ("missing-subagent-type-session",),
    ).fetchall()
    roles = {r["role"] for r in rows}
    assert roles == {"user"}
