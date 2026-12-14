"""S4: SessionEnd removes that session's status-line topic file
(topics_dir/{session_id}.txt), so the directory stops growing by one file per
session forever. Other sessions' files must be left alone."""

import pytest

from session_index import config, topic_capture
from tests.conftest import copy_fixture


@pytest.fixture
def topics_dir(tmp_path, monkeypatch):
    d = tmp_path / "session-topics"
    d.mkdir()
    monkeypatch.setattr(config, "get_topics_dir", lambda *_: d)
    monkeypatch.setattr(config, "get_db_path", lambda *_: tmp_path / "sessions.db")
    monkeypatch.setattr(topic_capture, "STATE_FILE", tmp_path / "topic-capture-state.json")
    monkeypatch.setattr(topic_capture, "trigger_full_index", lambda *_: None)
    return d


def test_session_end_removes_only_that_sessions_topic_file(topics_dir, projects_root, project_dir, monkeypatch):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    copy_fixture("noise-session", project_dir)
    (topics_dir / "noise-session.txt").write_text("Ending topic")
    (topics_dir / "other-session.txt").write_text("Still running")

    topic_capture.handle_session_end("noise-session")

    assert not (topics_dir / "noise-session.txt").exists()
    assert (topics_dir / "other-session.txt").read_text() == "Still running"


def test_session_end_removes_topic_file_even_without_transcript(topics_dir, projects_root, monkeypatch):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    (topics_dir / "gone-session.txt").write_text("Orphaned topic")
    (topics_dir / "other-session.txt").write_text("Still running")

    topic_capture.handle_session_end("gone-session")

    assert not (topics_dir / "gone-session.txt").exists()
    assert (topics_dir / "other-session.txt").exists()


def test_session_end_without_topic_file_is_a_no_op(topics_dir, projects_root, monkeypatch):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])

    topic_capture.handle_session_end("never-captured")

    assert list(topics_dir.iterdir()) == []


def test_session_end_still_records_final_topic_in_db(topics_dir, projects_root, project_dir, monkeypatch):
    written = []
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *args, **_kw: written.append(args))
    copy_fixture("noise-session", project_dir)

    topic_capture.handle_session_end("noise-session")

    assert [(sid, source) for sid, _topic, source, *_ in written] == [("noise-session", "hook_session_end")]
    assert not (topics_dir / "noise-session.txt").exists()


def test_pre_compact_still_uses_last_real_prompt(topics_dir, projects_root, project_dir, monkeypatch):
    """PreCompact fires before compaction writes its summary (the hook payload has
    only trigger/custom_instructions), so it keeps capturing the last real user
    prompt -- never a stale summary left by an earlier compaction."""
    written = []
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *args, **_kw: written.append(args))
    copy_fixture("compaction-session", project_dir)

    topic_capture.handle_pre_compact("compaction-session")

    topic = (topics_dir / "compaction-session.txt").read_text()
    assert "This session is being continued" not in topic
    assert written[0][1] == topic
    assert written[0][2] == "hook_precompact"
