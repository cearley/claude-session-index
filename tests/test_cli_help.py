"""Pins `sessions` --help text and argparse's invalid-choice errors before the typed-records change
turns the --by/--format choices into enums (D4, task 1.3): argparse must keep taking and showing the
same strings. Expectations live in tests/fixtures/cli_help/, captured from the code before the change.

argparse wraps help at the terminal width, so COLUMNS is fixed. The prog name comes from the parser's
explicit prog/usage, not argv[0]. The text is argparse's and changes between Python versions (even patch releases: the choice quoting
changed within 3.12), so the fixtures are CPython 3.12.11's and the tests run only on 3.12."""

import sys
from pathlib import Path

import pytest

from session_index import cli

pytestmark = pytest.mark.skipif(sys.version_info[:2] != (3, 12), reason="fixtures hold CPython 3.12.11's argparse text")

HELP_DIR = Path(__file__).parent / "fixtures" / "cli_help"
COLUMNS = "100"

HELP_CASES = {
    "top": [],
    "search": ["search"],
    "context": ["context"],
    "analytics": ["analytics"],
    "recent": ["recent"],
    "find": ["find"],
    "tools": ["tools"],
    "skills": ["skills"],
    "files": ["files"],
    "agents": ["agents"],
    "footprint": ["footprint"],
    "hooks": ["hooks"],
    "postmortem": ["postmortem"],
    "activity": ["activity"],
    "cost": ["cost"],
    "friction": ["friction"],
    "resume": ["resume"],
    "audit": ["audit"],
    "audit-first-tool": ["audit", "first-tool"],
    "report": ["report"],
    "report-memory": ["report", "memory"],
    "topics": ["topics"],
    "stats": ["stats"],
    "index": ["index"],
    "archive": ["archive"],
    "archive-status": ["archive", "status"],
    "archive-verify": ["archive", "verify"],
    "doctor": ["doctor"],
    "doctor-format": ["doctor", "format"],
}

ERROR_CASES = {
    "error-activity-by": ["activity", "--by", "week"],
    "error-activity-by-repeated": ["activity", "--by", "day,day"],
    "error-activity-format": ["activity", "--format", "xml"],
    "error-cost-by": ["cost", "--by", "client"],
    "error-friction-by": ["friction", "--by", "model"],
    "error-footprint-by": ["footprint", "--by", "prompt"],
}


def run_parser(args: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    """Run `sessions <args>` up to argparse's exit; return the exit code and what it printed."""
    monkeypatch.setenv("COLUMNS", COLUMNS)
    monkeypatch.setattr(sys, "argv", ["sessions", *args])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    captured = capsys.readouterr()
    code = exc.value.code
    assert isinstance(code, int)
    return code, captured.out if code == 0 else captured.err


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # argparse exits before any indexing, but keep the real DB and projects out of reach regardless.
    (tmp_path / "projects").mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(tmp_path / "projects"))
    monkeypatch.setenv("SESSION_INDEX_DB", str(tmp_path / "sessions.db"))


@pytest.mark.parametrize("name", HELP_CASES)
def test_help_unchanged(name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, text = run_parser([*HELP_CASES[name], "--help"], monkeypatch, capsys)
    assert code == 0
    assert text == (HELP_DIR / f"{name}.txt").read_text()


@pytest.mark.parametrize("name", ERROR_CASES)
def test_invalid_choice_error_unchanged(
    name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, text = run_parser(ERROR_CASES[name], monkeypatch, capsys)
    assert code == 2
    assert text == (HELP_DIR / f"{name}.txt").read_text()
