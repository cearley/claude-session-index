"""Schema creation, versioned migrations and the pre-A0 bootstrap (A0 step 1).

The fixtures under tests/fixtures/pre_a0_schemas/ are `.schema` dumps of a fresh
install at each commit that changed the schema before A0 (FTS5 shadow tables
left out; SQLite recreates them), so every DB that exists in the wild matches
one of them. NN in the file name is the migration version that state is at.
"""

import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

from session_index import cli, schema
from session_index.indexer import SessionIndexer
from session_index.search import SessionSearch

PRE_A0_DIR = Path(__file__).parent / "fixtures" / "pre_a0_schemas"
PRE_A0 = sorted(PRE_A0_DIR.glob("*.sql"))


def _version_of(fixture: Path) -> int:
    return int(fixture.name.split("_")[0])


def _load(db_path: Path, fixture: Path) -> None:
    conn = sqlite3.connect(db_path)
    conn.executescript(fixture.read_text())
    conn.close()


def _user_tables(conn) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'session_content_%' ORDER BY name"
    )
    return [r[0] for r in rows]


def signature(conn) -> dict:
    """Structure of a DB, ignoring column order and stored CREATE text (an
    ALTER TABLE ADD COLUMN appends its column at the end)."""
    sig = {}
    for table in _user_tables(conn):
        cols = frozenset(tuple(r)[1:6] for r in conn.execute(f"PRAGMA table_xinfo({table})"))
        indexes = frozenset(
            (r[1], r[2], r[3], tuple(c[2] for c in conn.execute(f"PRAGMA index_info({r[1]})")))
            for r in conn.execute(f"PRAGMA index_list({table})")
        )
        sig[table] = (cols, indexes)
    # index_info names an expression column None, so compare each index's CREATE text too (A5's expression index).
    for name, text in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
        sig[f"index {name}"] = re.sub(r"\s+", " ", text.replace("IF NOT EXISTS ", "")).strip()
    fts = conn.execute("SELECT sql FROM sqlite_master WHERE name='session_content'").fetchone()
    sig["session_content.sql"] = re.sub(r"\s+", " ", fts[0]) if fts else None
    return sig


def _open(db_path: Path, projects_root: Path) -> SessionIndexer:
    idx = SessionIndexer(db_path=db_path, projects_dirs=[projects_root])
    idx.connect()
    return idx


def _user_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


@pytest.fixture
def fresh_signature(tmp_path, projects_root):
    idx = _open(tmp_path / "fresh.db", projects_root)
    try:
        return signature(idx.conn)
    finally:
        idx.close()


def test_fixtures_cover_every_pre_a0_schema_state():
    assert [_version_of(f) for f in PRE_A0] == list(range(14))


def test_fresh_db_is_at_latest_version(indexer):
    assert schema.LATEST == 19
    assert _user_version(indexer.conn) == schema.LATEST


def test_fresh_db_matches_the_last_pre_a0_schema(tmp_path, fresh_signature):
    """schema.sql is a move of the old DDL plus the steps after A0: a fresh install equals the last pre-A0
    schema with those steps applied."""
    db = tmp_path / "pre.db"
    _load(db, PRE_A0[-1])
    conn = sqlite3.connect(db)
    ctx = schema.MigrationContext(lambda cwd, project, known: (known, project))
    try:
        for step in schema.STEPS:
            if step.version > _version_of(PRE_A0[-1]):
                step.run(conn, ctx)
        assert signature(conn) == fresh_signature
    finally:
        conn.close()


@pytest.mark.parametrize("fixture", PRE_A0, ids=lambda f: f.stem)
def test_bootstrap_infers_version_from_columns(tmp_path, fixture):
    db = tmp_path / "pre.db"
    _load(db, fixture)
    conn = sqlite3.connect(db)
    try:
        assert schema.infer_version(conn) == _version_of(fixture)
    finally:
        conn.close()


@pytest.mark.parametrize("fixture", PRE_A0, ids=lambda f: f.stem)
def test_pre_a0_db_upgrades_to_fresh_schema(tmp_path, projects_root, fixture, fresh_signature):
    db = tmp_path / "pre.db"
    _load(db, fixture)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, start_time, indexed_at) "
        "VALUES ('kept', 'demo', '/gone.jsonl', '2026-01-01T09:00:00', '2026-01-01T10:00:00')"
    )
    conn.commit()
    conn.close()

    idx = _open(db, projects_root)
    try:
        assert signature(idx.conn) == fresh_signature
        assert _user_version(idx.conn) == schema.LATEST
        assert [tuple(r) for r in idx.conn.execute("SELECT session_id, project FROM sessions")] == [("kept", "demo")]
    finally:
        idx.close()


def _extra_step(monkeypatch, run, version=None):
    version = version or schema.LATEST + 1
    monkeypatch.setattr(schema, "STEPS", (*schema.STEPS, schema.Step(version, "test_step", run)))
    return version


def test_steps_do_not_rerun_at_latest_version(tmp_path, projects_root, monkeypatch):
    db = tmp_path / "s.db"
    _open(db, projects_root).close()
    calls = []
    version = _extra_step(monkeypatch, lambda conn, ctx: calls.append(1))

    idx = _open(db, projects_root)
    assert _user_version(idx.conn) == version
    idx.close()
    _open(db, projects_root).close()
    assert calls == [1]


def test_failed_step_rolls_back_and_keeps_version(tmp_path, projects_root, monkeypatch):
    db = tmp_path / "s.db"
    _open(db, projects_root).close()

    def half_done(conn, ctx):
        conn.execute("ALTER TABLE sessions ADD COLUMN half_done TEXT")
        raise RuntimeError("boom")

    _extra_step(monkeypatch, half_done)
    with pytest.raises(RuntimeError, match="boom"):
        _open(db, projects_root)

    conn = sqlite3.connect(db)
    try:
        assert _user_version(conn) == schema.LATEST
        assert "half_done" not in {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
    finally:
        conn.close()


def test_failed_sql_step_rolls_back_and_keeps_version(tmp_path, projects_root, monkeypatch):
    """A .sql step's first statements must not persist when a later one
    fails (executescript would have committed them)."""
    db = tmp_path / "s.db"
    _open(db, projects_root).close()
    run = schema.sql_step_text(
        "ALTER TABLE sessions ADD COLUMN half_done TEXT;\nALTER TABLE no_such_table ADD COLUMN x;"
    )
    _extra_step(monkeypatch, run)
    with pytest.raises(sqlite3.OperationalError):
        _open(db, projects_root)

    conn = sqlite3.connect(db)
    try:
        assert _user_version(conn) == schema.LATEST
        assert "half_done" not in {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
    finally:
        conn.close()


def test_search_connect_does_not_change_schema(tmp_path):
    """Read paths never migrate: the oldest DB (no source_env) stays as it is."""
    db = tmp_path / "pre.db"
    _load(db, PRE_A0[0])
    search = SessionSearch(db_path=db)
    search.connect()
    try:
        assert "source_env" not in {r[1] for r in search.conn.execute("PRAGMA table_info(sessions)")}
        assert _user_version(search.conn) == 0
    finally:
        search.close()


def test_short_id_step_runs_once(tmp_path, projects_root):
    db = tmp_path / "s.db"
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, project_id, cwd, file_path, indexed_at) "
        "VALUES ('late', 'demo', 'demo', '/Users/testuser/work/demo', '/gone.jsonl', '2026-01-01')"
    )
    idx.conn.commit()
    idx.close()

    idx = _open(db, projects_root)
    try:
        assert idx.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "demo"
    finally:
        idx.close()


def _locked_wal_db(tmp_path, fixture):
    """A pre-A0 DB in WAL mode (as every indexer-opened DB is) with another
    writer holding its write lock."""
    db = tmp_path / "pre.db"
    _load(db, fixture)
    blocker = sqlite3.connect(db)
    blocker.execute("PRAGMA journal_mode=WAL")
    blocker.execute("BEGIN IMMEDIATE")
    return db, blocker


def test_bootstrap_waits_while_another_writer_holds_the_lock(tmp_path, projects_root, monkeypatch):
    """When a pre-A0 DB has only deferrable work left (the version stamp, the short-id step and the archive
    table), a held write lock must not make the connect fail, as it didn't before A0. Step 16 doesn't defer
    (test below), so the step list stops at 15 here."""
    monkeypatch.setattr(schema, "STEPS", schema.STEPS[:15])
    db, blocker = _locked_wal_db(tmp_path, PRE_A0[-1])
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root])
    idx.migration_timeout = 0.1
    try:
        idx.connect()
        assert _user_version(idx.conn) == 0
    finally:
        blocker.rollback()
        blocker.close()
        idx.close()
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == 15
    finally:
        idx.close()


def test_format_observations_step_raises_on_a_lock(tmp_path, projects_root):
    """Step 16 doesn't defer: a pass run without the tables would stamp its sessions parser version 16 with no
    observations, and they'd never be observed (A5 D7)."""
    db = tmp_path / "s.db"
    _at_step_15(db, projects_root)
    blocker = sqlite3.connect(db)
    blocker.execute("BEGIN IMMEDIATE")
    conn = sqlite3.connect(db, timeout=0.1)
    ctx = schema.MigrationContext(SessionIndexer(db_path=db, projects_dirs=[projects_root])._resolve_project_display)
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            schema.migrate(conn, ctx)
        assert _user_version(conn) == 15
    finally:
        blocker.rollback()
        blocker.close()
        conn.close()


def test_bootstrap_with_schema_steps_left_still_raises_on_a_lock(tmp_path, projects_root):
    """Schema steps don't defer: the indexer can't write rows against a
    schema that's behind."""
    db, blocker = _locked_wal_db(tmp_path, PRE_A0[12])
    conn = sqlite3.connect(db, timeout=0.1)
    ctx = schema.MigrationContext(SessionIndexer(db_path=db, projects_dirs=[projects_root])._resolve_project_display)
    try:
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            schema.migrate(conn, ctx)
        assert _user_version(conn) == 0
    finally:
        blocker.rollback()
        blocker.close()
        conn.close()


def test_concurrent_bootstrap_does_not_move_the_version_back(tmp_path, projects_root):
    """Writer B reads an unversioned DB (infers 12) while writer A holds the
    lock and finishes the upgrade. B must re-read the version under the lock,
    not stamp its stale 12 over A's 14 (which wedged every later connect on a
    duplicate-column error)."""
    db = tmp_path / "pre.db"
    _load(db, PRE_A0[12])
    a = sqlite3.connect(db, isolation_level=None)
    a.execute("PRAGMA journal_mode=WAL")
    a.execute("BEGIN IMMEDIATE")

    errors = []

    def writer_b():
        try:
            _open(db, projects_root).close()
        except Exception as e:  # surfaced in the main thread
            errors.append(e)

    b = threading.Thread(target=writer_b)
    b.start()
    time.sleep(0.5)  # B has inferred its version and is waiting for the lock
    a.execute("ALTER TABLE sessions ADD COLUMN interrupts INTEGER")
    a.execute("ALTER TABLE sessions ADD COLUMN tool_errors INTEGER")
    a.execute("ALTER TABLE sessions ADD COLUMN ask_user_questions INTEGER")
    a.execute("ALTER TABLE sessions ADD COLUMN corrections INTEGER")
    a.execute(f"PRAGMA user_version = {schema.LATEST}")
    a.execute("COMMIT")
    a.close()
    b.join(10)

    assert not b.is_alive(), "writer B hung"
    assert errors == []
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST
    finally:
        idx.close()


def test_columns_out_of_history_order_raise_a_clear_error(tmp_path, projects_root):
    """A DB whose columns aren't a prefix of the step list (e.g. last opened by
    an unmerged branch) must fail with a message naming the step, not a
    duplicate-column error on every connect."""
    db = tmp_path / "pre.db"
    _load(db, PRE_A0[1])
    conn = sqlite3.connect(db)
    conn.execute("ALTER TABLE sessions ADD COLUMN machine TEXT")
    conn.commit()
    conn.close()
    with pytest.raises(RuntimeError, match="machine"):
        _open(db, projects_root)


def test_newer_db_version_warns_and_leaves_it_alone(tmp_path, projects_root, capsys):
    db = tmp_path / "s.db"
    _open(db, projects_root).close()
    conn = sqlite3.connect(db)
    conn.execute(f"PRAGMA user_version = {schema.LATEST + 1}")
    conn.commit()
    conn.close()

    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST + 1
    finally:
        idx.close()
    assert "newer" in capsys.readouterr().err


def test_archive_files_step_adds_the_table_and_keeps_rows(tmp_path, projects_root):
    """Step 15 (A1 D2): a DB at version 14 gains archive_files and its index, and keeps its sessions."""
    db = tmp_path / "s.db"
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('kept', 'demo', '/x.jsonl', 'now')"
    )
    idx.conn.execute("DROP TABLE archive_files")
    idx.conn.execute("PRAGMA user_version = 14")
    idx.conn.commit()
    idx.close()
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST
        assert "archive_files" in _user_tables(idx.conn)
        indexes = [r[1] for r in idx.conn.execute("PRAGMA index_list(archive_files)")]
        assert "idx_archive_session" in indexes
        assert [r[0] for r in idx.conn.execute("SELECT session_id FROM sessions")] == ["kept"]
    finally:
        idx.close()


def _at_step_15(db, projects_root):
    """A DB as a step-15 release left it: one session, no format tables."""
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('kept', 'demo', '/x.jsonl', 'now')"
    )
    idx.conn.execute("DROP TABLE format_observations")
    idx.conn.execute("DROP TABLE format_reviews")
    idx.conn.execute("PRAGMA user_version = 15")
    idx.conn.commit()
    idx.close()


def test_format_observations_step_adds_the_tables_and_keeps_rows(tmp_path, projects_root, fresh_signature):
    """Step 16 (A5 D3): a DB at version 15 gains format_observations, its unique index and format_reviews."""
    db = tmp_path / "s.db"
    _at_step_15(db, projects_root)
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST
        assert signature(idx.conn) == fresh_signature
        indexes = {r[1]: r[2] for r in idx.conn.execute("PRAGMA index_list(format_observations)")}
        assert indexes == {"idx_format_observations_key": 1}
        assert [r[0] for r in idx.conn.execute("SELECT session_id FROM sessions")] == ["kept"]
    finally:
        idx.close()


def test_read_command_does_not_migrate_a_step_15_db(tmp_path, projects_root, monkeypatch, capsys):
    db = tmp_path / "s.db"
    _at_step_15(db, projects_root)
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), "recent"])
    cli.main()
    capsys.readouterr()
    conn = sqlite3.connect(db)
    try:
        assert _user_version(conn) == 15
        assert "format_observations" not in _user_tables(conn)
    finally:
        conn.close()


def _at_step_16(db, projects_root):
    """A DB as a step-16 release left it: one session with a tool row, no session_subagents (nor step 18's
    tables)."""
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('kept', 'demo', '/x.jsonl', 'now')"
    )
    idx.conn.execute("INSERT INTO session_tools (session_id, tool_name, use_count) VALUES ('kept', 'Read', 2)")
    idx.conn.execute("DROP TABLE session_subagents")
    idx.conn.execute("DROP TABLE session_turns")
    idx.conn.execute("DROP TABLE session_footprint")
    idx.conn.execute("DROP TABLE session_hooks")
    idx.conn.execute("DROP TABLE session_guardrails")
    idx.conn.execute("PRAGMA user_version = 16")
    idx.conn.commit()
    idx.close()


def test_session_subagents_step_adds_the_table_and_keeps_rows(tmp_path, projects_root, fresh_signature):
    """Step 17 (A2 D6): a DB at version 16 gains session_subagents and its index; existing rows stay."""
    db = tmp_path / "s.db"
    _at_step_16(db, projects_root)
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST
        assert signature(idx.conn) == fresh_signature
        indexes = [r[1] for r in idx.conn.execute("PRAGMA index_list(session_subagents)")]
        assert "idx_subagents_session" in indexes
        assert [tuple(r) for r in idx.conn.execute("SELECT session_id, tool_name, use_count FROM session_tools")] == [
            ("kept", "Read", 2)
        ]
    finally:
        idx.close()


def _at_step_17(db, projects_root):
    """A DB as a step-17 release left it: one session with a tool row, no footprint tables."""
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('kept', 'demo', '/x.jsonl', 'now')"
    )
    idx.conn.execute("INSERT INTO session_tools (session_id, tool_name, use_count) VALUES ('kept', 'Read', 2)")
    idx.conn.execute("DROP TABLE session_turns")
    idx.conn.execute("DROP TABLE session_footprint")
    idx.conn.execute("DROP TABLE session_hooks")
    idx.conn.execute("DROP TABLE session_guardrails")
    idx.conn.execute("PRAGMA user_version = 17")
    idx.conn.commit()
    idx.close()


def test_context_footprint_step_adds_the_tables_and_keeps_rows(tmp_path, projects_root, fresh_signature):
    """Step 18 (A3 D1): a DB at version 17 gains session_turns, session_footprint and its index; rows stay."""
    db = tmp_path / "s.db"
    _at_step_17(db, projects_root)
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == schema.LATEST
        assert signature(idx.conn) == fresh_signature
        indexes = [r[1] for r in idx.conn.execute("PRAGMA index_list(session_footprint)")]
        assert "idx_footprint_kind_name" in indexes
        assert [tuple(r) for r in idx.conn.execute("SELECT session_id, tool_name, use_count FROM session_tools")] == [
            ("kept", "Read", 2)
        ]
    finally:
        idx.close()


def test_context_footprint_step_does_not_defer() -> None:
    step = next(s for s in schema.STEPS if s.version == 18)
    assert not step.defers_on_lock


def _at_step_18(db, projects_root):
    """A DB as a step-18 release left it: one session with a tool row, no hook tables."""
    idx = _open(db, projects_root)
    idx.conn.execute(
        "INSERT INTO sessions (session_id, project, file_path, indexed_at) VALUES ('kept', 'demo', '/x.jsonl', 'now')"
    )
    idx.conn.execute("INSERT INTO session_tools (session_id, tool_name, use_count) VALUES ('kept', 'Read', 2)")
    idx.conn.execute("DROP TABLE session_hooks")
    idx.conn.execute("DROP TABLE session_guardrails")
    idx.conn.execute("PRAGMA user_version = 18")
    idx.conn.commit()
    idx.close()


def test_hook_activity_step_adds_the_tables_and_keeps_rows(tmp_path, projects_root, fresh_signature):
    """Step 19 (A4 D1): a DB at version 18 gains session_hooks, its index and session_guardrails; rows stay."""
    db = tmp_path / "s.db"
    _at_step_18(db, projects_root)
    idx = _open(db, projects_root)
    try:
        assert _user_version(idx.conn) == 19
        assert signature(idx.conn) == fresh_signature
        indexes = [r[1] for r in idx.conn.execute("PRAGMA index_list(session_hooks)")]
        assert "idx_hooks_name" in indexes
        assert [tuple(r) for r in idx.conn.execute("SELECT session_id, tool_name, use_count FROM session_tools")] == [
            ("kept", "Read", 2)
        ]
    finally:
        idx.close()


def test_hook_activity_step_does_not_defer() -> None:
    step = next(s for s in schema.STEPS if s.version == 19)
    assert not step.defers_on_lock


def test_read_command_does_not_migrate_a_step_16_db(tmp_path, projects_root, monkeypatch, capsys):
    db = tmp_path / "s.db"
    _at_step_16(db, projects_root)
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), "recent"])
    cli.main()
    capsys.readouterr()
    conn = sqlite3.connect(db)
    try:
        assert _user_version(conn) == 16
        assert "session_subagents" not in _user_tables(conn)
    finally:
        conn.close()


def test_connect_leaves_foreign_keys_off(indexer):
    """Child rows hold a child key in the per-session tables' session_id, which their FOREIGN KEY ... REFERENCES
    sessions declarations would reject, so foreign keys must stay off (A2 D1, DOMAIN.md Subagent)."""
    assert indexer.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 0
