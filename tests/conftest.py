import dataclasses
import json
import shutil
import time
from pathlib import Path

import pytest

from session_index import archive_spawn, config
from session_index.indexer import SessionIndexer
from session_index.records import FindSession

FIXTURES_DIR = Path(__file__).parent / "fixtures"
REAL_ARCHIVE = Path.home() / ".session-index" / "archive"


RUN_STARTED = time.time()  # the real archive's entries newer than this are checked at the end


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Run test_real_archive_is_untouched last, so it sees what every other test did."""
    items.sort(key=lambda item: item.name == "test_real_archive_is_untouched")


@pytest.fixture(autouse=True)
def _tmp_index_paths(tmp_path, monkeypatch):
    """Point the archive, DB and projects env vars at tmp paths for every test (and its children), so nothing
    that falls back to config reaches the real ones."""
    monkeypatch.setenv("SESSION_INDEX_ARCHIVE", str(tmp_path / "env-archive"))
    monkeypatch.setenv("SESSION_INDEX_DB", str(tmp_path / "env-sessions.db"))
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(tmp_path / "env-projects"))
    monkeypatch.setattr(config, "_cached_config", None)


@pytest.fixture
def real_copier() -> None:
    """Opt in to the hooks' real background copier: the autouse stub below is skipped."""


@pytest.fixture(autouse=True)
def _no_background_copier(request, monkeypatch):
    """Hooks called in-process start no detached copier (it would outlive the test) unless it uses real_copier."""
    if "real_copier" not in request.fixturenames:
        monkeypatch.setattr(archive_spawn, "start_copy", lambda *_a, **_kw: None)


def fixture_path(name: str) -> Path:
    """Path to a fixture JSONL file by session_id (its filename stem)."""
    return FIXTURES_DIR / f"{name}.jsonl"


def read_entries(path: Path) -> list[dict]:
    """Parse a JSONL file into entries, for tests that call
    session_index.parsing.scan_transcript directly instead of going through
    SessionIndexer._parse_session."""
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.fixture
def projects_root(tmp_path):
    """A projects_dir containing one project subfolder, ready for the indexer to scan."""
    root = tmp_path / "projects"
    root.mkdir()
    return root


@pytest.fixture
def project_dir(projects_root):
    d = projects_root / "-Users-testuser-work-demo-project"
    d.mkdir()
    return d


@pytest.fixture
def indexer(tmp_path, projects_root):
    db_path = tmp_path / "sessions.db"
    idx = SessionIndexer(db_path=db_path, projects_dirs=[projects_root])
    idx.connect()
    yield idx
    idx.close()


def copy_fixture(name: str, project_dir: Path) -> Path:
    """Copy fixtures/<name>.jsonl into project_dir, keeping <name> as the session_id."""
    dst = project_dir / f"{name}.jsonl"
    shutil.copy(fixture_path(name), dst)
    return dst


def find_session(session_id: str, **fields: str | None) -> FindSession:
    """A `find` row for tests of code that reads a few of its fields; the rest are None."""
    row = dict.fromkeys(f.name for f in dataclasses.fields(FindSession))
    return FindSession(**{**row, "session_id": session_id, "file_path": "", **fields})
