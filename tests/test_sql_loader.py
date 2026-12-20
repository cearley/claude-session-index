"""Named-query loader (A0 step 2): `.sql` files with `-- name:` headers, one
annotated attribute per query, checked when the class is defined."""

import re
import sqlite3

import pytest

from session_index import sql
from session_index.indexer import SessionIndexer


def test_queries_load_as_class_attributes():
    class Demo(sql.Queries, source="-- name: one\nSELECT 1;\n\n-- name: two\n-- a comment\nSELECT 2\n"):
        one: str
        two: str

    assert Demo.one == "SELECT 1;"
    assert Demo.two == "-- a comment\nSELECT 2"


def test_a_declared_query_missing_from_the_file_raises():
    with pytest.raises(ValueError, match="missing.*two"):

        class Demo(sql.Queries, source="-- name: one\nSELECT 1\n"):
            one: str
            two: str


def test_a_query_in_the_file_but_not_declared_raises():
    with pytest.raises(ValueError, match="undeclared.*two"):

        class Demo(sql.Queries, source="-- name: one\nSELECT 1\n-- name: two\nSELECT 2\n"):
            one: str


def test_a_duplicate_name_raises():
    with pytest.raises(ValueError, match="duplicate.*one"):

        class Demo(sql.Queries, source="-- name: one\nSELECT 1\n-- name: one\nSELECT 2\n"):
            one: str


def test_sql_before_the_first_header_raises():
    with pytest.raises(ValueError, match="before the first"):

        class Demo(sql.Queries, source="SELECT 0;\n-- name: one\nSELECT 1\n"):
            one: str


def test_an_empty_query_raises():
    with pytest.raises(ValueError, match="empty.*one"):

        class Demo(sql.Queries, source="-- name: one\n\n-- name: two\nSELECT 2\n"):
            one: str
            two: str


def test_every_packaged_query_file_is_loaded():
    """Each sql/*.sql query file (not the schema) backs one Queries class."""
    from importlib import resources

    files = {p.name for p in (resources.files("session_index") / "sql").iterdir() if p.name.endswith(".sql")}
    assert {cls.file for cls in sql.Queries.registry} == files - {"schema.sql"}


def _all_queries():
    """Fixed queries; templated ones (with `{slots}`) are EXPLAINed filled, in test_sql_slots.py."""
    return [
        (cls.__name__, name, text)
        for cls in sql.Queries.registry
        for name, text in cls.queries.items()
        if not sql.slot_names(text)
    ]


@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("explain")
    (tmp / "projects").mkdir()
    idx = SessionIndexer(db_path=tmp / "s.db", projects_dirs=[tmp / "projects"])
    idx.connect()
    yield idx.conn
    idx.close()


@pytest.mark.parametrize(("cls", "name", "text"), _all_queries(), ids=lambda v: v if len(v) < 40 else "")
def test_every_query_compiles_against_a_fresh_schema(fresh_db, cls, name, text):
    """EXPLAIN catches typos and missing tables/columns without running anything."""
    code = re.sub(r"'[^']*'", "", re.sub(r"(?m)^\s*--[^\n]*", "", text))  # drop comment lines, then literals
    named = set(re.findall(r":(\w+)", code))  # format.sql's queries take named parameters
    params = dict.fromkeys(named) if named else [None] * code.count("?")
    fresh_db.execute(f"EXPLAIN {text}", params)


def test_connect_sets_up_the_connection(tmp_path):
    conn = sql.connect(tmp_path / "s.db", wal=True)
    try:
        assert conn.row_factory is sqlite3.Row
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == sql.BUSY_TIMEOUT_MS
    finally:
        conn.close()


def test_connect_for_reading_leaves_the_journal_mode(tmp_path):
    conn = sql.connect(tmp_path / "s.db")
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        conn.close()


def test_a_query_named_like_a_loader_attribute_raises():
    with pytest.raises(ValueError, match="file.*reserved"):

        class Demo(sql.Queries, source="-- name: file\nSELECT 1\n"):
            file: str  # pyright: ignore[reportIncompatibleVariableOverride]


def test_script_mode_imports_and_indexes(tmp_path):
    """The modules keep `except ImportError` fallbacks for running with
    session_index/ itself on sys.path; the SQL layer must not break them
    (imports, schema.sql and migration files, query files)."""
    import subprocess
    import sys
    from pathlib import Path

    pkg_dir = Path(sql.__file__).parent.parent
    (tmp_path / "projects").mkdir()
    code = f"""
import sys
sys.path.insert(0, {str(pkg_dir)!r})
from pathlib import Path
import cli, config, indexer, search, topic_capture
idx = indexer.SessionIndexer(db_path=Path({str(tmp_path / "s.db")!r}), projects_dirs=[Path({str(tmp_path / "projects")!r})])
idx.connect()
print(idx.conn.execute("PRAGMA user_version").fetchone()[0])
idx.close()
print(config.ensure_indexed(Path({str(tmp_path / "s.db")!r}), [Path({str(tmp_path / "projects")!r})]))
"""
    env = {"HOME": str(tmp_path), "SESSION_INDEX_PROJECTS": str(tmp_path / "projects"), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split()[0] == "16"


def test_script_mode_stats_and_search_read_their_records(tmp_path):
    """In script mode cli.py and search.py use the top-level `records` module, while stats()
    may build its DbStats through the installed `session_index` package: a different class.
    `sessions stats` must still print the real counts, and a search hit its snippet line."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    from tests.conftest import fixture_path

    pkg_dir = Path(sql.__file__).parent.parent
    project = tmp_path / "projects" / "-Users-testuser-work-demo-project"
    project.mkdir(parents=True)
    shutil.copy(fixture_path("agent-skill-session"), project / "agent-skill-session.jsonl")
    db = tmp_path / "s.db"
    code = f"""
import sys
sys.path.insert(0, {str(pkg_dir)!r})
from pathlib import Path
import cli, indexer
idx = indexer.SessionIndexer(db_path=Path({str(db)!r}), projects_dirs=[Path({str(project.parent)!r})])
idx.connect()
idx.backfill_all()
idx.close()
for argv in (["stats"], ["search", "checkpoint", "--include-automated"]):
    sys.argv = ["sessions", "--db-path", {str(db)!r}, *argv]
    cli.main()
"""
    env = {"HOME": str(tmp_path), "SESSION_INDEX_PROJECTS": str(project.parent), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert "  Sessions:  1\n" in out.stdout
    assert "  Tools:     2 distinct\n" in out.stdout
    assert '    "' in out.stdout  # the search hit's snippet line


def test_script_mode_analytics_and_context_read_their_records(tmp_path):
    """In script mode analyzer.py builds its Analytics and Context records from the top-level
    `records` package; `sessions analytics` and `sessions context` must still print real lines."""
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    from tests.conftest import fixture_path

    pkg_dir = Path(sql.__file__).parent.parent
    project = tmp_path / "projects" / "-Users-testuser-work-demo-project"
    project.mkdir(parents=True)
    shutil.copy(fixture_path("agent-skill-session"), project / "agent-skill-session.jsonl")
    db = tmp_path / "s.db"
    code = f"""
import sys
sys.path.insert(0, {str(pkg_dir)!r})
from pathlib import Path
import cli, indexer
idx = indexer.SessionIndexer(db_path=Path({str(db)!r}), projects_dirs=[Path({str(project.parent)!r})])
idx.connect()
idx.backfill_all()
idx.close()
for argv in (["analytics", "--include-automated"], ["context", "agent-skill"]):
    sys.argv = ["sessions", "--db-path", {str(db)!r}, *argv]
    cli.main()
"""
    env = {"HOME": str(tmp_path), "SESSION_INDEX_PROJECTS": str(project.parent), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert "  save-session                  1 sessions       1 uses\n" in out.stdout  # analytics' By skill
    assert "│ → claude --resume agent-skill-session\n" in out.stdout  # the context header card
