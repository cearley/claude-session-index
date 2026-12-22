"""The index's schema: creation, versioned migrations, and the pre-A0 bootstrap.

A new database gets `sql/schema.sql` and is stamped with the latest version.
An existing one is brought forward by `STEPS`, one ordered list of `.sql`
files (`sql/migrations/NNNN_<name>.sql`) and Python functions, tracked by
`PRAGMA user_version`. Each step commits together with its version bump, so a
step that fails or defers leaves the version where it was and runs again on
the next writer connect. Databases from before versioning (user_version 0)
are placed by `infer_version`, which looks at their tables and columns.

Only writers (`SessionIndexer.connect`) call `migrate`; read paths never
change the schema.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

try:
    from .sql import BUSY_TIMEOUT_MS, MigrationSQL, read_sql
except ImportError:  # script mode: session_index/ itself on sys.path
    from sql import BUSY_TIMEOUT_MS, MigrationSQL, read_sql

ProjectResolver = Callable[[str | None, str, str | None], tuple[str | None, str | None]]


@dataclass(frozen=True)
class MigrationContext:
    """What Python steps may need beyond the connection. `resolve_project` is
    `SessionIndexer._resolve_project_display`; `lock_timeout` is how long a
    deferrable step waits for another writer before trying again next time."""

    resolve_project: ProjectResolver
    lock_timeout: float = 5.0


StepRunner = Callable[[sqlite3.Connection, MigrationContext], None]


def _never_applied(_conn: sqlite3.Connection) -> bool:
    return False


@dataclass(frozen=True)
class Step:
    version: int
    name: str
    run: StepRunner
    # Bootstrap only: does an unversioned DB already have this step's change?
    applied: Callable[[sqlite3.Connection], bool] = _never_applied
    # Roll back and retry on a later connect when another writer holds the lock.
    defers_on_lock: bool = False


def _execute_statements(conn: sqlite3.Connection, sql: str) -> None:
    """Run a SQL script statement by statement inside the caller's
    transaction (executescript would commit it first)."""
    buf = ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            conn.execute(buf)
            buf = ""
    if any(ln.strip() and not ln.strip().startswith("--") for ln in buf.splitlines()):
        raise ValueError(f"incomplete SQL statement: {buf.strip()[:80]}")


def sql_step_text(sql: str) -> StepRunner:
    def run(conn: sqlite3.Connection, _ctx: MigrationContext) -> None:
        _execute_statements(conn, sql)

    return run


def sql_step(file_name: str) -> StepRunner:
    def run(conn: sqlite3.Connection, ctx: MigrationContext) -> None:
        sql_step_text(read_sql(f"migrations/{file_name}"))(conn, ctx)

    return run


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    """Column names of `table`; empty when it doesn't exist."""
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _has_column(table: str, column: str) -> Callable[[sqlite3.Connection], bool]:
    return lambda conn: column in _columns(conn, table)


def _has_table(table: str) -> Callable[[sqlite3.Connection], bool]:
    return lambda conn: bool(_columns(conn, table))


# -- Python steps ---------------------------------------------------------------


def delete_orphan_projects(conn: sqlite3.Connection) -> None:
    """Delete `projects` rows no session references any more (no commit)."""
    conn.execute(MigrationSQL.delete_orphan_projects)


def _full_path_project_ids(conn: sqlite3.Connection, ctx: MigrationContext) -> None:
    """Move rows still on a pre-full-path short project_id (including frozen
    rows whose transcript is gone): recompute the id from the stored cwd with
    the short id as hint, upsert the projects rows (first_seen = their
    sessions' earliest start), then prune."""
    rows = conn.execute(MigrationSQL.short_project_id_rows).fetchall()
    now = datetime.now().isoformat()
    for session_id, cwd, project, short_id in rows:
        project_id, name = ctx.resolve_project(cwd, project, short_id)
        conn.execute(MigrationSQL.set_session_project_id, (project_id, session_id))
        conn.execute(
            MigrationSQL.upsert_project_name,
            (project_id, name, now, now),
        )
        conn.execute(
            MigrationSQL.refresh_project_first_seen,
            (project_id,),
        )
    delete_orphan_projects(conn)


# -- The step list --------------------------------------------------------------
# Order is the schema's git history (see the migration files' headers); the
# bootstrap relies on it, because before A0 every connect applied every
# missing change, so any real DB holds a prefix of this list.

STEPS: tuple[Step, ...] = (
    Step(1, "source_env", sql_step("0001_source_env.sql"), _has_column("sessions", "source_env")),
    Step(2, "parser_version", sql_step("0002_parser_version.sql"), _has_column("sessions", "parser_version")),
    Step(
        3,
        "skills_and_compaction_count",
        sql_step("0003_skills_and_compaction_count.sql"),
        _has_column("sessions", "compaction_count"),
    ),
    Step(4, "active_time", sql_step("0004_active_time.sql"), _has_column("sessions", "active_minutes")),
    Step(5, "projects", sql_step("0005_projects.sql"), _has_column("sessions", "project_id")),
    Step(6, "session_models", sql_step("0006_session_models.sql"), _has_column("sessions", "message_count")),
    Step(7, "machine", sql_step("0007_machine.sql"), _has_column("sessions", "machine")),
    Step(8, "content_role", sql_step("0008_content_role.sql"), _has_column("session_content", "role")),
    Step(9, "session_files", sql_step("0009_session_files.sql"), _has_table("session_files")),
    Step(10, "is_automated", sql_step("0010_is_automated.sql"), _has_column("sessions", "is_automated")),
    Step(11, "session_activity", sql_step("0011_session_activity.sql"), _has_table("session_activity")),
    Step(12, "session_events", sql_step("0012_session_events.sql"), _has_table("session_events")),
    Step(13, "friction_signals", sql_step("0013_friction_signals.sql"), _has_column("sessions", "interrupts")),
    # Data rewrite, never detectable from columns: runs once on every pre-A0 DB.
    Step(14, "full_path_project_ids", _full_path_project_ids, defers_on_lock=True),
    # Defers like step 14, so a held lock never fails a writer's connect: without the table, the archive's
    # copies are written without rows, which the next pass adds (A1 D4).
    Step(15, "archive_files", sql_step("0015_archive_files.sql"), defers_on_lock=True),
    # Doesn't defer: a pass that ran without the tables would stamp its sessions 16 unobserved (A5 D7).
    Step(16, "format_observations", sql_step("0016_format_observations.sql")),
    # Doesn't defer, like 16: a pass without the table would stamp sessions 17 with no children (A2 D6).
    Step(17, "session_subagents", sql_step("0017_session_subagents.sql")),
    # Doesn't defer, like 16 and 17: a pass without the tables would stamp sessions 18 with no footprints (A3 D1).
    Step(18, "context_footprint", sql_step("0018_context_footprint.sql")),
    # Doesn't defer, like 16-18: a pass without the tables would stamp sessions 19 with no hooks (A4 D1).
    Step(19, "hook_activity", sql_step("0019_hook_activity.sql")),
)

LATEST = STEPS[-1].version


# -- Runner ---------------------------------------------------------------------
# Every pass takes the write lock first (BEGIN IMMEDIATE) and only then reads
# user_version, so two writers upgrading at once can't act on a stale version:
# the second sees the first one's progress and carries on from there.


def _latest() -> int:
    # Read STEPS at call time (tests extend it); LATEST is the shipped value.
    return STEPS[-1].version


def _user_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _set_user_version(conn: sqlite3.Connection, version: int) -> None:
    conn.execute(f"PRAGMA user_version = {int(version)}")


def infer_version(conn: sqlite3.Connection) -> int:
    """Version of an unversioned DB: the last step of the longest prefix of
    STEPS whose change it already has."""
    version = 0
    for step in STEPS:
        if not step.applied(conn):
            break
        version = step.version
    return version


def _check_inferred(conn: sqlite3.Connection, version: int) -> None:
    """A later step that's already applied means the DB isn't a prefix of the
    history (an unmerged branch, a hand edit); replaying would fail on a
    duplicate column every connect, so stop with a message instead."""
    ahead = [s.name for s in STEPS if s.version > version and s.applied(conn)]
    if ahead:
        raise RuntimeError(
            f"Unrecognized index schema: it has step {version + 1} missing but later "
            f"steps applied ({', '.join(ahead)}). Restore a backup or delete the DB to re-index."
        )


def _pending_steps_defer(conn: sqlite3.Connection) -> bool:
    """Lock-free peek: may this pass wait only `lock_timeout` and then defer?
    True when every step still to run defers on a lock. Versions only move
    forward, so a stale peek can only make this stricter, never wrong."""
    version = _user_version(conn)
    if version == 0:
        if not _columns(conn, "sessions"):
            return False
        version = infer_version(conn)
    return all(s.defers_on_lock for s in STEPS if s.version > version)


def _run_pass(conn: sqlite3.Connection, ctx: MigrationContext) -> bool:
    """With the write lock held: create, stamp, or apply the next step.
    False once the DB is up to date."""
    version = _user_version(conn)
    if version >= _latest():
        if version > _latest():
            print(
                f"Warning: index schema version {version} is newer than this release knows ({_latest()}); "
                "upgrade claude-session-index.",
                file=sys.stderr,
            )
        return False
    if version == 0 and not _columns(conn, "sessions"):
        _execute_statements(conn, read_sql("schema.sql"))
        _set_user_version(conn, _latest())
        return True
    if version == 0:
        version = infer_version(conn)
        _check_inferred(conn, version)
    step = next(s for s in STEPS if s.version > version)
    step.run(conn, ctx)
    _set_user_version(conn, step.version)
    return True


def _locked_pass(conn: sqlite3.Connection, ctx: MigrationContext) -> bool:
    """One transaction: lock, pass, commit. False when done or deferred."""
    defers = _pending_steps_defer(conn)
    if defers:
        conn.execute(f"PRAGMA busy_timeout={int(ctx.lock_timeout * 1000)}")
    try:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            if defers and "locked" in str(e):
                return False
            raise
        try:
            progressed = _run_pass(conn, ctx)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        return progressed
    finally:
        if defers:
            conn.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")


def migrate(conn: sqlite3.Connection, ctx: MigrationContext) -> None:
    """Bring the database to the latest schema version (writers only)."""
    if _user_version(conn) == _latest():
        return
    while _locked_pass(conn, ctx):
        pass
