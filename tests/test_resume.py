"""N3: `sessions resume` (serves UC5, "where did we leave off"). Composes
existing per-session data -- no new table. `find(branch=...)` narrows the
candidate list; `last_messages()` re-reads the raw JSONL (parsing boundary,
reuses text.py's F1 cleaning) for the last few prompts and Claude's last
reply; `latest_compaction_summary()` reads the existing session_topics rows;
`_resume_command()` builds the exact `claude --resume` invocation."""

from session_index.analyzer import last_messages
from session_index.cli import _resume_command
from session_index.search import SessionSearch
from tests.conftest import copy_fixture


def test_find_filters_by_branch(indexer, project_dir):
    compaction_path = copy_fixture("compaction-session", project_dir)
    basic_path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(compaction_path))
    indexer.index_session(file_path=str(basic_path))
    indexer.conn.execute(
        "UPDATE sessions SET git_branch='feature/oauth-refactor' WHERE session_id=?",
        ("compaction-session",),
    )
    indexer.conn.commit()

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    results = searcher.find(branch="oauth")

    assert len(results) == 1
    assert results[0]["session_id"] == "compaction-session"


def test_find_results_carry_the_fields_resume_needs(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    results = searcher.find(limit=5)

    r = next(res for res in results if res["session_id"] == "compaction-session")
    assert r["cwd"] == "/Users/testuser/work/demo-project"
    assert r["git_branch"] == "main"
    assert r["file_path"].endswith("compaction-session.jsonl")


def test_last_messages_returns_cleaned_user_prompts_in_chronological_order(project_dir):
    path = copy_fixture("compaction-session", project_dir)
    result = last_messages(path, n_user=3)

    assert result["user_prompts"] == [
        "Let's refactor the auth module.",
        "Great, now also add rate limiting.",
    ]


def test_last_messages_limits_to_n_most_recent_prompts(project_dir):
    path = copy_fixture("compaction-session", project_dir)
    result = last_messages(path, n_user=1)

    assert result["user_prompts"] == ["Great, now also add rate limiting."]


def test_last_messages_returns_claudes_last_reply(project_dir):
    path = copy_fixture("compaction-session", project_dir)
    result = last_messages(path, n_user=3)

    assert result["last_assistant"] == "Added rate limiting to the login endpoint."


def test_last_messages_on_missing_file_returns_empty(tmp_path):
    result = last_messages(tmp_path / "does-not-exist.jsonl")

    assert result == {"user_prompts": [], "last_assistant": None}


def test_latest_compaction_summary_is_found(indexer, project_dir):
    path = copy_fixture("compaction-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    summary = searcher.latest_compaction_summary("compaction-session")

    assert summary is not None
    assert "continued from a previous conversation" in summary


def test_latest_compaction_summary_is_none_without_compaction(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    summary = searcher.latest_compaction_summary("basic-session")

    assert summary is None


def test_resume_command_omits_claude_config_dir_for_the_default_environment():
    row = {
        "session_id": "abc123",
        "cwd": "/Users/testuser/work/demo-project",
        "source_env": "/Users/testuser/.claude/projects",
    }
    assert _resume_command(row) == "cd /Users/testuser/work/demo-project && claude --resume abc123"


def test_resume_command_includes_claude_config_dir_for_a_named_environment():
    row = {
        "session_id": "abc123",
        "cwd": "/Users/testuser/work/demo-project",
        "source_env": "/Users/testuser/.claude-work/projects",
    }
    assert _resume_command(row) == (
        "cd /Users/testuser/work/demo-project && "
        "CLAUDE_CONFIG_DIR=/Users/testuser/.claude-work claude --resume abc123"
    )
