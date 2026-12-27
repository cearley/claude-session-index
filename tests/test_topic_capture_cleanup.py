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


# --- PostCompact: the compaction summary arrives in the hook payload --------------

# Synthetic summary shaped like Claude Code's `compact_summary` PostCompact field:
# a <summary> wrapper around numbered sections, section 1 holding the intent.
FAKE_SUMMARY = """<summary>
1. Primary Request and Intent:
   The user asked to rename the gizmo registry. Everything else was incidental.

2. Key Technical Concepts:
   - Nothing real here.

8. Current Work:
   - Renaming is half done.
</summary>"""


def _capture_db_writes(monkeypatch):
    written = []
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *args, **_kw: written.append(args))
    return written


def test_post_compact_stores_summary_as_hook_postcompact(topics_dir, projects_root, monkeypatch):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(topic_capture, "_STDIN_DATA", {"session_id": "s1", "compact_summary": FAKE_SUMMARY})
    written = _capture_db_writes(monkeypatch)

    topic_capture.handle_post_compact("s1")

    assert [(sid, topic, source) for sid, topic, source, *_ in written] == [
        ("s1", "The user asked to rename the gizmo registry", "hook_postcompact")
    ]
    assert (topics_dir / "s1.txt").read_text() == "The user asked to rename the gizmo registry"


@pytest.mark.usefixtures("topics_dir")
def test_post_compact_without_section_headings_uses_first_sentence(projects_root, monkeypatch):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    payload = {"compact_summary": "<summary>Fixed the flaky sprocket test. Then tidied up.</summary>"}
    monkeypatch.setattr(topic_capture, "_STDIN_DATA", payload)
    written = _capture_db_writes(monkeypatch)

    topic_capture.handle_post_compact("s1")

    assert [w[1] for w in written] == ["Fixed the flaky sprocket test"]


@pytest.mark.parametrize(
    "payload", [{}, {"compact_summary": ""}, {"compact_summary": None}, {"compact_summary": "<summary> </summary>"}]
)
def test_post_compact_without_usable_summary_writes_nothing(topics_dir, projects_root, monkeypatch, payload):
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(topic_capture, "_STDIN_DATA", payload)
    written = _capture_db_writes(monkeypatch)

    topic_capture.handle_post_compact("s1")

    assert written == []
    assert list(topics_dir.iterdir()) == []


@pytest.mark.usefixtures("topics_dir")
def test_precompact_and_postcompact_rows_coexist(projects_root, project_dir, monkeypatch, tmp_path):
    """Full cycle against a real (temp) DB: both hook rows survive side by side."""
    import sqlite3

    from session_index.indexer import SessionIndexer

    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    copy_fixture("compaction-session", project_dir)
    idx = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=[projects_root])
    idx.connect()
    idx.close()

    topic_capture.handle_pre_compact("compaction-session")
    monkeypatch.setattr(topic_capture, "_STDIN_DATA", {"compact_summary": FAKE_SUMMARY})
    topic_capture.handle_post_compact("compaction-session")

    conn = sqlite3.connect(tmp_path / "sessions.db")
    rows = conn.execute(
        "SELECT source, topic FROM session_topics WHERE session_id = ? ORDER BY id", ("compaction-session",)
    ).fetchall()
    conn.close()
    sources = [r[0] for r in rows]
    assert sources == ["hook_precompact", "hook_postcompact"]
    assert rows[1][1] == "The user asked to rename the gizmo registry"
    assert rows[0][1] != rows[1][1]
