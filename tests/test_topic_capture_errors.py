"""topic_capture's error handling (A0b, D7): a hook must not fail the user's turn, but it must not
swallow KeyboardInterrupt or SystemExit either."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import topic_capture

REPO = Path(__file__).resolve().parent.parent


class _StateFile:
    """Stands in for STATE_FILE: exists, and reading it raises the given exception."""

    def __init__(self, exc: BaseException):
        self.exc = exc

    def exists(self) -> bool:
        return True

    def read_text(self) -> str:
        raise self.exc


def test_corrupt_state_file_reads_as_empty(tmp_path, monkeypatch):
    state = tmp_path / "topic-capture-state.json"
    state.write_text("{not json")
    monkeypatch.setattr(topic_capture, "STATE_FILE", state)
    assert topic_capture.load_state() == {}


def test_unreadable_state_file_reads_as_empty(monkeypatch):
    monkeypatch.setattr(topic_capture, "STATE_FILE", _StateFile(PermissionError("denied")))
    assert topic_capture.load_state() == {}


class _UncheckableStateFile:
    """Stands in for STATE_FILE: checking whether it exists raises OSError."""

    def exists(self) -> bool:
        raise PermissionError("denied")


def test_non_object_state_file_reads_as_empty(tmp_path, monkeypatch):
    state = tmp_path / "topic-capture-state.json"
    monkeypatch.setattr(topic_capture, "STATE_FILE", state)
    for text in ("[]", '["a"]', "3", '"text"', "null", "true"):
        state.write_text(text)
        assert topic_capture.load_state() == {}, text
    monkeypatch.setattr(topic_capture, "STATE_FILE", _UncheckableStateFile())
    assert topic_capture.load_state() == {}


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), SystemExit(3)])
def test_state_read_does_not_swallow_interrupts(monkeypatch, exc):
    monkeypatch.setattr(topic_capture, "STATE_FILE", _StateFile(exc))
    with pytest.raises(type(exc)):
        topic_capture.load_state()


@pytest.mark.parametrize(
    "payload",
    [
        "not json at all",
        "{",
        "",
        "[]",
        "null",
        "3",
        '"text"',
        '{"session_id": 5}',  # wrongly typed fields reach the handlers' own checks
        '{"session_id": "x-malformed", "compact_summary": 7}',
    ],
)
@pytest.mark.parametrize("event", [[], ["UserPromptSubmit"], ["PostCompact"], ["SessionEnd"]])
def test_hook_exits_zero_on_malformed_payload(tmp_path, payload, event):
    empty = tmp_path / "no-projects"
    empty.mkdir()
    inherited = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE_")}
    env = {
        **inherited,
        "HOME": str(tmp_path),
        "SESSION_INDEX_PROJECTS": str(empty),
        "SESSION_INDEX_DB": str(tmp_path / "sessions.db"),
        "SESSION_INDEX_TOPICS": str(tmp_path / "topics"),
    }
    result = subprocess.run(
        [sys.executable, "-m", "session_index.topic_capture", *event],
        input=payload,
        capture_output=True,
        text=True,
        env=env,
        cwd=REPO,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    assert not (tmp_path / "sessions.db").exists()
