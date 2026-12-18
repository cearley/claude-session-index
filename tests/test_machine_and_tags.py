"""F7: write `machine` properly (socket.gethostname()) instead of leaving it an
orphan column, and auto-derive `tags` from skills/slash-commands used when the
old `>>> NAME ...... [tags]` title convention didn't set any (fixes B7).

`machine` is an environment fact (who indexed this, not what the transcript
says), so it stays in SessionIndexer._parse_session; `tags` is a pure
transcript fact, so those tests go straight through parsing.scan_transcript.
"""

import socket

from session_index.parsing import scan_transcript
from tests.conftest import copy_fixture, fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def parse_tags(session_id: str):
    return scan_transcript(read_entries(fixture_path(session_id)), IDLE_GAP_MINUTES)


def test_machine_is_the_real_hostname(indexer):
    data = indexer._parse_session(fixture_path("basic-session"))
    assert data["machine"] == socket.gethostname()


def test_indexing_writes_machine_column(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute(
        "SELECT machine FROM sessions WHERE session_id=?", ("basic-session",)
    ).fetchone()
    assert row["machine"] == socket.gethostname()


def test_tags_auto_derived_from_skills_and_slash_commands_when_no_explicit_tags():
    facts = parse_tags("agent-skill-session")
    assert facts.tags is not None
    assert "save-session" in facts.tags


def test_explicit_title_tags_are_not_overridden_by_auto_derivation():
    facts = parse_tags("custom-title-session")
    # custom-title-session's ">>> ... [infra, tooling]" convention sets tags
    # explicitly; auto-derivation must not override it even if skills were used.
    assert facts.tags == "infra, tooling"


def test_no_tags_when_neither_explicit_nor_any_skills_used():
    facts = parse_tags("basic-session")
    assert facts.tags is None
