"""Resume command quoting and topic-capture fixes (OpenSpec change
fix-resume-and-topic-capture): shell-quoted resume commands, periodic capture
counting real turns, candidates via text.classify_user_entry, and SessionEnd
cleanup that no longer leaks state or topic files."""

import json
import os
import time
from datetime import datetime, timedelta

import pytest

from session_index import config, topic_capture
from session_index.cli import _resume_command
from tests.conftest import copy_fixture
from tests.test_cli_characterization import FIXTURE_NAMES, run_cli

# -- resume command ------------------------------------------------------------


def test_resume_command_quotes_paths():
    row = {
        "session_id": "abc123",
        "cwd": "/Users/test user/it's here",
        "source_env": "/Users/test user/.claude-work/projects",
    }
    assert _resume_command(row) == (
        "cd '/Users/test user/it'\"'\"'s here' && "
        "CLAUDE_CONFIG_DIR='/Users/test user/.claude-work' claude --resume abc123"
    )


def test_resume_command_without_cwd_has_no_cd():
    assert _resume_command({"session_id": "abc123", "source_env": "/u/.claude/projects"}) == "claude --resume abc123"
    assert _resume_command({"session_id": "abc123", "cwd": "", "source_env": "/u/.claude-work/projects"}) == (
        "CLAUDE_CONFIG_DIR=/u/.claude-work claude --resume abc123"
    )


@pytest.fixture
def seeded_db(indexer, project_dir):
    for name in FIXTURE_NAMES:
        indexer.index_session(file_path=str(copy_fixture(name, project_dir)))
    return indexer.db_path


def _write_other_project_session(project_dir):
    entries = [
        {
            "type": "user",
            "cwd": "/Users/testuser/work/other-project",
            "gitBranch": "main",
            "timestamp": f"2026-03-01T09:0{i}:00.000Z",
            "message": {"content": f"Prompt number {i} in the other project"},
        }
        for i in range(3)
    ]
    path = project_dir / "other-project-session.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def test_resume_dot_project_from_the_cli(seeded_db, indexer, project_dir, monkeypatch, capsys):
    indexer.index_session(file_path=str(_write_other_project_session(project_dir)))
    monkeypatch.setattr("os.getcwd", lambda: "/Users/testuser/work/demo-project")

    run_cli(monkeypatch, seeded_db, ["resume", "--project", ".", "-n", "10"])

    out = capsys.readouterr().out
    assert "claude --resume basic-session" in out
    assert "other-project-session" not in out


def test_resume_branch_from_the_cli(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["resume", "--project", "demo", "--branch", "nomatch"])
    assert capsys.readouterr().out == "No matching sessions.\n"

    run_cli(monkeypatch, seeded_db, ["resume", "--project", "demo", "--branch", "main"])
    assert "claude --resume" in capsys.readouterr().out


# -- topic capture: shared setup ----------------------------------------------


@pytest.fixture
def hooks(tmp_path, projects_root, monkeypatch):
    """Isolated topics dir, state file and projects dir; DB writes recorded."""
    topics = tmp_path / "session-topics"
    topics.mkdir()
    state_file = tmp_path / "topic-capture-state.json"
    written = []
    reindexed = []
    monkeypatch.setattr(config, "get_topics_dir", lambda *_: topics)
    monkeypatch.setattr(config, "get_projects_dirs", lambda: [projects_root])
    monkeypatch.setattr(topic_capture, "STATE_FILE", state_file)
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *args, **_kw: written.append(args))
    monkeypatch.setattr(topic_capture, "trigger_full_index", lambda sid, _path: reindexed.append(sid))
    return {"topics": topics, "state_file": state_file, "written": written, "reindexed": reindexed}


def _prompt(i):
    return {"type": "user", "message": {"content": f"Please work on step number {i} of the plan"}}


TOOL_RESULT = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}}


def _transcript(project_dir, session_id, real_turns, tool_results=0):
    entries = [_prompt(i) for i in range(real_turns)] + [TOOL_RESULT] * tool_results
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def _state(hooks):
    f = hooks["state_file"]
    return json.loads(f.read_text()) if f.exists() else {}


# -- periodic capture counts real turns ----------------------------------------


def test_periodic_capture_waits_for_ten_real_turns(hooks, project_dir):
    _transcript(project_dir, "busy", real_turns=9, tool_results=30)

    topic_capture.handle_user_prompt_submit("busy")

    assert hooks["written"] == []
    assert not (hooks["topics"] / "busy.txt").exists()


def test_periodic_capture_at_ten_real_turns(hooks, project_dir):
    _transcript(project_dir, "ten", real_turns=10, tool_results=5)

    topic_capture.handle_user_prompt_submit("ten")

    assert (hooks["topics"] / "ten.txt").read_text() == "Please work on step number 9 of the plan"
    assert [(a[0], a[2], a[3]) for a in hooks["written"]] == [("ten", "hook_periodic", 10)]
    assert _state(hooks)["ten"]["last_capture_at"] == 10
    assert "updated_at" in _state(hooks)["ten"]


def test_periodic_capture_waits_for_the_next_interval(hooks, project_dir):
    _transcript(project_dir, "s", real_turns=10)
    topic_capture.handle_user_prompt_submit("s")
    _transcript(project_dir, "s", real_turns=15, tool_results=20)
    topic_capture.handle_user_prompt_submit("s")
    assert len(hooks["written"]) == 1

    _transcript(project_dir, "s", real_turns=20)
    topic_capture.handle_user_prompt_submit("s")
    assert [a[3] for a in hooks["written"]] == [10, 20]


def test_periodic_capture_without_transcript_does_nothing(hooks):
    topic_capture.handle_user_prompt_submit("nowhere")
    assert hooks["written"] == []
    assert _state(hooks) == {}


# -- candidates via the shared classifier --------------------------------------


def _slash(name, args=""):
    content = f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>"
    if args:
        content += f"\n<command-args>{args}</command-args>"
    return {"type": "user", "message": {"content": content}}


def test_slash_command_contributes_its_arguments(project_dir):
    entries = [_prompt(1), _slash("clear"), _slash("ralph", "implement the login page redesign")]
    path = project_dir / "slash.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))

    candidates = topic_capture.extract_recent_user_messages(path)

    assert candidates == ["Please work on step number 1 of the plan", "implement the login page redesign"]
    assert not any("<command-name>" in c for c in candidates)


# -- SessionEnd cleanup --------------------------------------------------------


def test_session_end_without_transcript_clears_state(hooks):
    hooks["state_file"].write_text(json.dumps({"gone": {"last_capture_at": 10, "updated_at": _now()}}))

    topic_capture.handle_session_end("gone")

    assert "gone" not in _state(hooks)


def test_session_end_reindexes_and_clears_state(hooks, project_dir):
    _transcript(project_dir, "done", real_turns=3)
    hooks["state_file"].write_text(json.dumps({"done": {"last_capture_at": 10, "updated_at": _now()}}))

    topic_capture.handle_session_end("done")

    assert hooks["reindexed"] == ["done"]
    assert "done" not in _state(hooks)


def _now(days_ago=0):
    return (datetime.now() - timedelta(days=days_ago)).isoformat()


def _age(path, days):
    old = time.time() - days * 86400
    os.utime(path, (old, old))


def test_session_end_prunes_stale_leftovers(hooks):
    hooks["state_file"].write_text(
        json.dumps(
            {
                "crashed": {"last_capture_at": 10, "updated_at": _now(days_ago=8)},
                "running": {"last_capture_at": 20, "updated_at": _now(days_ago=1)},
            }
        )
    )
    for name, days in (("crashed", 8), ("running", 1)):
        f = hooks["topics"] / f"{name}.txt"
        f.write_text(name)
        _age(f, days)

    topic_capture.handle_session_end("ending")

    assert set(_state(hooks)) == {"running"}
    assert sorted(p.name for p in hooks["topics"].iterdir()) == ["running.txt"]


def test_prune_stamps_legacy_state_entries(hooks):
    hooks["state_file"].write_text(json.dumps({"legacy": {"last_capture_at": 10}}))

    topic_capture.handle_session_end("ending")

    entry = _state(hooks)["legacy"]
    assert entry["last_capture_at"] == 10
    assert datetime.fromisoformat(entry["updated_at"]) > datetime.now() - timedelta(minutes=1)


def test_resume_cli_card_ends_with_the_resume_command(seeded_db, monkeypatch, capsys):
    """Regression guard: the CLI card still prints the cd-prefixed command
    (quoting itself is covered by test_resume_command_quotes_paths)."""
    run_cli(monkeypatch, seeded_db, ["resume", "--project", "demo", "-n", "1"])
    out = capsys.readouterr().out
    assert "→ cd /Users/testuser/work/demo-project && " in out
    assert "cd ?" not in out


def test_capture_point_from_the_old_count_is_reset(hooks, project_dir):
    """State written before real-turn counting holds raw user-line counts,
    which can exceed the new count; it must not block capture forever."""
    _transcript(project_dir, "inflight", real_turns=10)
    hooks["state_file"].write_text(json.dumps({"inflight": {"last_capture_at": 300, "updated_at": _now()}}))

    topic_capture.handle_user_prompt_submit("inflight")

    assert [a[3] for a in hooks["written"]] == [10]
    assert _state(hooks)["inflight"]["last_capture_at"] == 10


def test_prune_failure_does_not_abort_session_end(hooks, project_dir, monkeypatch):
    _transcript(project_dir, "done", real_turns=3)

    def boom(_state):
        raise PermissionError("topics dir unreadable")

    monkeypatch.setattr(topic_capture, "prune_stale", boom)

    topic_capture.handle_session_end("done")

    assert hooks["reindexed"] == ["done"]
    assert "done" not in _state(hooks)


def test_prune_skips_a_file_that_vanishes(hooks, monkeypatch):
    """Another hook process may delete a topic file between glob and stat."""
    gone = hooks["topics"] / "racing.txt"
    gone.write_text("x")
    real_glob = type(hooks["topics"]).glob

    def glob_then_vanish(self, pattern):
        for p in real_glob(self, pattern):
            p.unlink()
            yield p

    monkeypatch.setattr(type(hooks["topics"]), "glob", glob_then_vanish)

    assert topic_capture.prune_stale({}) == {}
