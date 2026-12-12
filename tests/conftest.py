import shutil
from pathlib import Path

import pytest

from session_index.indexer import SessionIndexer

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def fixture_path(name: str) -> Path:
    """Path to a fixture JSONL file by session_id (its filename stem)."""
    return FIXTURES_DIR / f"{name}.jsonl"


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
