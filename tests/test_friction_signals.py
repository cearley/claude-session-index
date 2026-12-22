"""N8: friction signals. Four per-session counts on `sessions` --
`interrupts`, `tool_errors`, `ask_user_questions`, `corrections` -- and
`sessions friction`, which counts per project (or skill) the sessions with
at least one of each.

Shapes were sampled from real transcripts (Dec 2026) before these tests
were written; the fixtures are synthetic copies of those shapes:
- an interrupt is a `user` entry whose text starts `[Request interrupted by
  user` (`]` or ` for tool use]`). A tool result that merely quotes that
  text (e.g. grep output) is not one.
- a tool error is a `tool_result` block with `is_error: true` (a boolean;
  false or absent otherwise). A user rejecting a tool call is one of these
  too -- its result text says so and carries `is_error: true` -- and is
  often followed by a separate `[Request interrupted by user for tool use]`
  entry, which counts as an interrupt.
- `AskUserQuestion` is the tool_use `name`, verbatim.
"""

import sqlite3
import sys

from session_index import cli, parsing, transcript_scan
from session_index import config as config_module
from session_index.search import SessionSearch
from tests.conftest import copy_fixture, fixture_path, read_entries

IDLE_GAP_MINUTES = 15
PATTERNS = list(config_module.DEFAULTS.correction_patterns)
FRICTION_FIXTURES = (
    "interrupt-session",
    "tool-error-session",
    "ask-user-question-session",
    "correction-session",
)


def _facts(name, patterns=PATTERNS):
    return parsing.scan_transcript(read_entries(fixture_path(name)), IDLE_GAP_MINUTES, patterns)


def test_parser_version_bumped_for_friction_signals():
    assert parsing.PARSER_VERSION >= 14  # 14 added friction counts; later bumps keep them


# --- detection (parsing.scan_transcript) ---


def test_interrupt_marker_is_counted():
    facts = _facts("interrupt-session")
    assert facts.interrupts == 1


def test_marker_quoted_inside_a_tool_result_is_not_an_interrupt():
    # interrupt-session's Bash result contains the marker text but isn't one.
    facts = _facts("interrupt-session")
    assert facts.interrupts == 1
    assert facts.tool_errors == 0


def test_tool_results_with_is_error_are_counted():
    # A failing Bash and a user-rejected Edit, both is_error: true. The
    # API-error placeholder reply isn't a tool result, so it doesn't count.
    facts = _facts("tool-error-session")
    assert facts.tool_errors == 2


def test_tool_rejection_marker_counts_as_an_interrupt():
    facts = _facts("tool-error-session")
    assert facts.interrupts == 1


def test_ask_user_question_calls_are_counted():
    facts = _facts("ask-user-question-session")
    assert facts.ask_user_questions == 1


def test_correction_patterns_match_real_turns_case_and_apostrophe_insensitively():
    # "No, I meant ..." and "That's not right ..." (typed with a curly
    # apostrophe) match;
    # the slash command's args do not count, nor do the other turns.
    facts = _facts("correction-session")
    assert facts.corrections == 2


def test_correction_patterns_come_from_the_caller():
    assert _facts("correction-session", patterns=["ship it"]).corrections == 1
    assert _facts("correction-session", patterns=[]).corrections == 0


def test_sessions_without_friction_count_zero():
    facts = _facts("basic-session")
    assert (facts.interrupts, facts.ask_user_questions, facts.corrections) == (0, 0, 0)


# --- config ---


def test_get_correction_patterns_defaults(monkeypatch):
    monkeypatch.setattr(config_module, "_cached_config", None)
    monkeypatch.setattr(config_module, "_load_config_file", lambda: {})
    assert config_module.get_correction_patterns() == list(config_module.DEFAULTS.correction_patterns)
    assert "i meant" in config_module.get_correction_patterns()


def test_get_correction_patterns_reads_config(monkeypatch):
    monkeypatch.setattr(config_module, "_cached_config", None)
    monkeypatch.setattr(config_module, "_load_config_file", lambda: {"correction_patterns": ["try again"]})
    assert config_module.get_correction_patterns() == ["try again"]


# --- persistence (indexer) ---


def _index_all(indexer, project_dir, names=FRICTION_FIXTURES):
    indexer.correction_patterns = PATTERNS
    for name in names:
        indexer.index_session(file_path=str(copy_fixture(name, project_dir)))


def _counts(indexer, session_id):
    return tuple(
        indexer.conn.execute(
            "SELECT interrupts, tool_errors, ask_user_questions, corrections FROM sessions WHERE session_id=?",
            (session_id,),
        ).fetchone()
    )


def test_friction_counts_are_persisted(indexer, project_dir):
    _index_all(indexer, project_dir)
    assert _counts(indexer, "interrupt-session") == (1, 0, 0, 0)
    assert _counts(indexer, "tool-error-session") == (1, 2, 0, 0)
    assert _counts(indexer, "ask-user-question-session") == (0, 0, 1, 0)
    assert _counts(indexer, "correction-session") == (0, 0, 0, 2)


def test_friction_columns_are_added_to_an_existing_db(indexer, projects_root):
    # Simulate a pre-N8 database: today's schema minus the four columns.
    db_path = indexer.db_path
    indexer.close()
    conn = sqlite3.connect(db_path)
    for col in ("interrupts", "tool_errors", "ask_user_questions", "corrections"):
        conn.execute(f"ALTER TABLE sessions DROP COLUMN {col}")
    conn.execute("PRAGMA user_version = 0")  # pre-A0 DBs carry no schema version
    conn.commit()
    conn.close()

    from session_index.indexer import SessionIndexer

    idx = SessionIndexer(db_path=db_path, projects_dirs=[projects_root])
    idx.connect()
    try:
        cols = {r[1] for r in idx.conn.execute("PRAGMA table_info(sessions)")}
    finally:
        idx.close()
    assert {"interrupts", "tool_errors", "ask_user_questions", "corrections"} <= cols


# --- query (SessionSearch.friction) ---


def _friction(indexer, **kwargs):
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.connect()
    try:
        return searcher.friction(**kwargs)
    finally:
        searcher.close()


def test_friction_by_project_counts_sessions_with_each_signal(indexer, project_dir):
    _index_all(indexer, project_dir)
    [row] = _friction(indexer, by="project")
    assert row.label == "demo project"  # projects.name, not the raw folder
    assert row.session_count == 4
    assert row.interrupted == 2
    assert row.tool_errored == 1
    assert row.asked_user == 1
    assert row.corrected == 1


def test_friction_by_skill_groups_through_session_skills(indexer, project_dir):
    _index_all(indexer, project_dir)
    rows = {r.label: r for r in _friction(indexer, by="skill")}
    # Only correction-session used a skill (/review); sessions without one
    # have no skill bucket.
    assert set(rows) == {"/review"}
    assert rows["/review"].session_count == 1
    assert rows["/review"].corrected == 1


def test_friction_since_filters_on_last_activity(indexer, project_dir):
    _index_all(indexer, project_dir)
    assert _friction(indexer, by="project", since="2099-01-01T00:00:00") == []


def test_friction_excludes_automated_sessions_by_default(indexer, project_dir):
    _index_all(indexer, project_dir)
    indexer.conn.execute("UPDATE sessions SET is_automated=1 WHERE session_id='interrupt-session'")
    indexer.conn.commit()
    [row] = _friction(indexer, by="project")
    assert row.session_count == 3
    assert row.interrupted == 1
    [row] = _friction(indexer, by="project", include_automated=True)
    assert row.session_count == 4


def test_friction_leaves_out_rows_not_parsed_since_n8(indexer, project_dir):
    # A row from before N8 (or frozen because its transcript is gone) has
    # NULL counts -- unmeasured, not zero friction.
    _index_all(indexer, project_dir)
    indexer.conn.execute(
        "UPDATE sessions SET interrupts=NULL, tool_errors=NULL, ask_user_questions=NULL, corrections=NULL "
        "WHERE session_id='ask-user-question-session'"
    )
    indexer.conn.commit()
    [row] = _friction(indexer, by="project")
    assert row.session_count == 3
    assert row.asked_user == 0


# --- CLI ---


def _run_cli(monkeypatch, db_path, args):
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db_path), *args])
    cli.main()


def test_cli_friction_by_project(indexer, project_dir, monkeypatch, capsys):
    _index_all(indexer, project_dir)
    _run_cli(monkeypatch, indexer.db_path, ["friction", "--by", "project"])
    out = capsys.readouterr().out
    assert "interrupt" in out
    assert "tool_error" in out
    assert "ask_user" in out
    assert "correction" in out
    line = next(ln for ln in out.splitlines() if "demo project" in ln)
    assert line.split()[-5:] == ["4", "2", "1", "1", "1"]


def test_cli_friction_by_skill_and_days(indexer, project_dir, monkeypatch, capsys):
    _index_all(indexer, project_dir)
    _run_cli(monkeypatch, indexer.db_path, ["friction", "--by", "skill"])
    assert "/review" in capsys.readouterr().out
    _run_cli(monkeypatch, indexer.db_path, ["friction", "--days", "7"])
    assert capsys.readouterr().out == "No sessions in range.\n"


def test_blocks_and_denials_count_as_tool_errors() -> None:
    """A4 D2: relabelling happens after the counts, and a Stop hook's block is no tool result."""
    facts, snapshots = transcript_scan.scan(read_entries(fixture_path("hooks-session")), PATTERNS, "t")
    assert facts.tool_errors == 3
    assert [h.kind.value for h in snapshots.guardrails] == ["hook_block", "denied", "hook_block"]
