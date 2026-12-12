"""F7: write `machine` properly (socket.gethostname()) instead of leaving it an
orphan column, and auto-derive `tags` from skills/slash-commands used when the
old `>>> NAME ...... [tags]` title convention didn't set any (fixes B7)."""

import socket

from session_index.indexer import SessionIndexer
from tests.conftest import copy_fixture, fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_machine_is_the_real_hostname():
    data = parse("basic-session")
    assert data["machine"] == socket.gethostname()


def test_indexing_writes_machine_column(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute(
        "SELECT machine FROM sessions WHERE session_id=?", ("basic-session",)
    ).fetchone()
    assert row["machine"] == socket.gethostname()


def test_tags_auto_derived_from_skills_and_slash_commands_when_no_explicit_tags():
    data = parse("agent-skill-session")
    assert data["tags"] is not None
    assert "save-session" in data["tags"]


def test_explicit_title_tags_are_not_overridden_by_auto_derivation():
    data = parse("custom-title-session")
    # custom-title-session's ">>> ... [infra, tooling]" convention sets tags
    # explicitly; auto-derivation must not override it even if skills were used.
    assert data["tags"] == "infra, tooling"


def test_no_tags_when_neither_explicit_nor_any_skills_used():
    data = parse("basic-session")
    assert data["tags"] is None
