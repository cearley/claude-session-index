"""Characterization: every table's rows after indexing every fixture, against a committed snapshot.

Pins refactors of the parse and write path (A5 group 0) and checks that observing the format changes no
other table (A5 group 3). Columns that hold the time of the run, the host, the tmp path or a hash of the
file's mtime are left out. To regenerate after an intended change, run with `UPDATE_GOLDEN=1` and review the
diff of `tests/fixtures/index_rows_golden.json`.
"""

import contextlib
import io
import json
import os
import shutil
import sqlite3
import time
from pathlib import Path

import pytest

from session_index.indexer import SessionIndexer
from tests.conftest import FIXTURES_DIR

GOLDEN = FIXTURES_DIR / "index_rows_golden.json"
TABLES = (
    "sessions",
    "projects",
    "session_topics",
    "session_tools",
    "session_agents",
    "session_skills",
    "session_models",
    "session_files",
    "session_activity",
    "session_events",
    "session_turns",
    "session_footprint",
    "session_hooks",
    "session_guardrails",
    "session_content",
)
VOLATILE = {"indexed_at", "last_modified", "file_hash", "machine", "id", "first_seen", "last_seen"}


def _index_all_fixtures(tmp_path: Path) -> Path:
    projects = tmp_path / "projects"
    project = projects / "-Users-testuser-work-golden"
    project.mkdir(parents=True)
    for src in sorted(FIXTURES_DIR.glob("*.jsonl")):
        shutil.copy(src, project / src.name)
    db_path = tmp_path / "sessions.db"
    indexer = SessionIndexer(db_path=db_path, projects_dirs=[projects], archive_dir=tmp_path / "archive")
    indexer.connect()
    with contextlib.redirect_stdout(io.StringIO()):
        indexer.backfill_all(progress_interval=10_000)
    indexer.close()
    return db_path


def _dump(db_path: Path, tmp_path: Path) -> dict[str, list[dict[str, object]]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    out: dict[str, list[dict[str, object]]] = {}
    for table in TABLES:
        rows = []
        for row in conn.execute(f"SELECT * FROM {table}"):  # noqa: S608 -- fixed table names
            kept = {k: row[k] for k in row.keys() if k not in VOLATILE}  # noqa: SIM118 -- sqlite3.Row
            rows.append({k: v.replace(str(tmp_path), "<TMP>") if isinstance(v, str) else v for k, v in kept.items()})
        out[table] = sorted(rows, key=lambda r: json.dumps(r, sort_keys=True))
    conn.close()
    return out


def test_index_rows_match_golden(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with monkeypatch.context() as m:
        m.setenv("TZ", "America/Chicago")  # session_activity buckets by local date
        time.tzset()
        dump = _dump(_index_all_fixtures(tmp_path), tmp_path)
    time.tzset()
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(dump, indent=1, sort_keys=True) + "\n")
    assert dump == json.loads(GOLDEN.read_text())
