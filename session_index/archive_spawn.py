"""The hooks' background copier (A1 D4): `start_copy` in the hook, `spawn_copy` to start it, `_copy_main` in it.

The hook resolves the DB and archive dir from config and starts `python archive_spawn.py copy ...` detached, by
path, so it works installed or not; the child never resolves config. The child sweeps the session through
`archive.sweep_session`, on the DB only if it exists and has `archive_files`, opened `mode=rw` so it is never
created and its header never changes. It prints nothing; failures go to the copy-errors log.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import warnings
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from subprocess import DEVNULL, Popen

try:
    try:
        from . import config
        from .archive import sweep_session
        from .archive_store import log_problems
        from .sql import ArchiveSQL, connect
    except ImportError:  # script mode: session_index/ itself on sys.path
        import config
        from archive import sweep_session
        from archive_store import log_problems
        from sql import ArchiveSQL, connect
except (ImportError, ImportWarning) as e:  # the copier can't load the package: one line in the log, stdlib only
    if __name__ != "__main__":
        raise
    _dirs = [a.removeprefix("--archive-dir=") for a in sys.argv if a.startswith("--archive-dir=")]
    with suppress(Exception), open(Path(_dirs[0]) / ".copy-errors.log", "a", encoding="utf-8") as _log:
        _log.write(f"{datetime.now().isoformat(timespec='seconds')} archive_spawn.py: {e!r}\n")
    sys.exit(0)


_DROPPED_ENV = frozenset({"PYTHONSAFEPATH", "PYTHONWARNINGS", "PYTHONDEVMODE"})


def start_copy(transcript: Path, *, transcript_only: bool) -> Popen[bytes] | None:
    """A hook's copy of its session: the DB and archive dir resolved from config here, in the parent, then the
    copier spawned. Prints one stderr line if it can't start, and never raises."""
    # The copier is meant to outlive the hook: don't let the dropped Popen warn at exit (PYTHONWARNINGS=error).
    warnings.filterwarnings("ignore", r"subprocess \d+ is still running", ResourceWarning)
    try:
        db_path, archive_dir = config.get_db_path(), config.get_archive_dir()
        env = str(transcript.parent.parent)  # the string the pass stores
        return spawn_copy(
            transcript, db_path=db_path, archive_dir=archive_dir, source_env=env, transcript_only=transcript_only
        )
    except Exception as e:  # the hook must not fail the user's turn
        print(f"Archive copy not started: {' '.join(str(e).split())}", file=sys.stderr)
        return None


def spawn_copy(
    transcript: Path, *, db_path: Path, archive_dir: Path, source_env: str, transcript_only: bool
) -> Popen[bytes]:
    """Start the copier detached, in its own session with no stdio, and return without waiting. Run by path, it
    needs its folder on sys.path, so PYTHONSAFEPATH is removed for it; so are the warning settings, which would
    turn script mode's relative-import ImportWarning into a failure, and which it has nowhere to print."""
    cmd = [sys.executable, str(Path(__file__).resolve()), "copy", f"--db={db_path}", f"--archive-dir={archive_dir}"]
    cmd += [f"--source-env={source_env}", *(["--transcript-only"] if transcript_only else []), "--", str(transcript)]
    env = {k: v for k, v in os.environ.items() if k not in _DROPPED_ENV}
    # This interpreter and this file; the rest are paths, passed as arguments with no shell.
    return Popen(cmd, start_new_session=True, stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL, env=env)  # noqa: S603


def _copy_main(argv: list[str]) -> None:
    """The copier: one sweep of the session. An unreadable DB is logged and the copy still written, without rows."""
    parser = argparse.ArgumentParser(prog="archive_spawn.py")
    parser.add_argument("command", choices=["copy"])
    parser.add_argument("transcript", type=Path)
    for flag in ("--db", "--archive-dir"):
        parser.add_argument(flag, type=Path, required=True)
    parser.add_argument("--source-env", required=True)
    parser.add_argument("--transcript-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        conn = _open_db(args.db)
    except Exception as e:
        conn = None
        with suppress(Exception):  # the sweep still runs, and logs its own problems
            log_problems(args.archive_dir, [f"{args.db}: {e!r}"])
    sweep_session(conn, args.transcript, args.source_env, args.archive_dir, sidecars=not args.transcript_only)
    if conn is not None:
        conn.close()


def _open_db(db_path: Path) -> sqlite3.Connection | None:
    """The copier's DB, opened `mode=rw` so it is never created; None when it doesn't exist or lacks
    `archive_files` (unmigrated: copies without rows, which the next pass adds). No journal-mode switch: a DB
    with the table was made WAL by its index pass, and one without it is left as it is."""
    if not db_path.exists():
        return None
    conn = connect(f"{db_path.absolute().as_uri()}?mode=rw", uri=True)
    if conn.execute(ArchiveSQL.has_archive_table).fetchone() is None:
        conn.close()
        return None
    return conn


if __name__ == "__main__":
    with suppress(Exception):
        _copy_main(sys.argv[1:])
