"""`sessions archive status`, `sessions archive verify` and pruning (A1 D7, D8).

Fixtures are test_archive.py's: a tmp projects dir, a tmp DB and a tmp archive_dir. `hook_env` points the CLI's
config at them, and CONFIG_FILE is a tmp file, so no test reads or writes the real config, DB or archive."""

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

import pytest

from session_index import archive_admin, archive_store, cli, config
from session_index.indexer import SessionIndexer
from session_index.records import ArchiveFile
from tests.conftest import copy_fixture
from tests.test_archive import (
    PROJECT,
    SID,
    archive_dir,
    copy_bytes,
    grow,
    hook_env,
    idx,
    line,
    members_of,
    row_of,
    rows,
    session,
    sweep,
    tree,
)

__all__ = ["archive_dir", "hook_env", "idx", "session"]  # fixtures shared with test_archive.py

OTHER = "events-session"
DAY_NS = 86400 * 10**9


@pytest.fixture(autouse=True)
def tmp_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A tmp config file, absent until a test writes it."""
    path = tmp_path / "config.json"
    monkeypatch.setattr(config, "CONFIG_FILE", path)
    monkeypatch.setattr(config, "_cached_config", None)
    return path


def keep_days(path: Path, monkeypatch: pytest.MonkeyPatch, days: int) -> None:
    path.write_text(json.dumps({"archive_keep_days": days}))
    monkeypatch.setattr(config, "_cached_config", None)


def run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str) -> tuple[int, str]:
    """(exit code, stdout) of `sessions --db-path <db> <args>`."""
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), *args])
    code = 0
    try:
        cli.main()
    except SystemExit as e:
        code = int(e.code or 0)
    return code, capsys.readouterr().out


def fields(out: str) -> dict[str, str]:
    """`archive status`'s `label: value` lines."""
    return {k.strip(): v.strip() for k, _, v in (ln.partition(":") for ln in out.splitlines()) if v}


def status(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> dict[str, str]:
    code, out = run(monkeypatch, capsys, db, "archive", "status")
    assert code == 0
    return fields(out)


def verify(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *flags: str
) -> tuple[int, list[str]]:
    code, out = run(monkeypatch, capsys, db, "archive", "verify", *flags)
    return code, out.splitlines()


def summary(ok: int = 0, pending: int = 0, mismatched: int = 0, unreadable: int = 0, missing: int = 0) -> str:
    n = ok + pending + mismatched + unreadable + missing
    return (
        f"Verified {n} copies: {ok} ok, {pending} pending, {mismatched} mismatched, {unreadable} unreadable, "
        f"{missing} missing"
    )


def move_away(path: Path, tmp_path: Path) -> Path:
    gone = tmp_path / "moved-away"
    gone.mkdir(exist_ok=True)
    return Path(shutil.move(path, gone / path.name))


def three_members(i: SessionIndexer, transcript: Path, archive_dir: Path) -> None:
    i.index_incremental()
    for n in range(2):
        grow(transcript, line(f"turn {n}"))
        assert sweep(i, transcript, archive_dir) == []
    assert row_of(i, transcript).members == 3


def flip_a_byte(copy: Path) -> None:
    """Change one byte inside the deflate data, keeping the inode."""
    with copy.open("r+b") as f:
        f.seek(20)
        b = f.read(1)
        f.seek(20)
        f.write(bytes([b[0] ^ 0xFF]))


def set_row(i: SessionIndexer, path: Path, **values: object) -> None:
    sets = ", ".join(f"{k} = ?" for k in values)
    i.db.execute(f"UPDATE archive_files SET {sets} WHERE source_path = ?", (*values.values(), str(path)))
    i.db.commit()


# --- status ----------------------------------------------------------------------------------


def test_archive_status_counts(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    project_dir: Path,
    archive_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    other = copy_fixture(OTHER, project_dir)
    idx.index_incremental()
    found = rows(idx)
    move_away(other, tmp_path)
    archive_store.log_problems(archive_dir, ["first failure", "the latest failure"])
    got = status(monkeypatch, capsys, idx.db_path)
    assert got["Archive"] == str(archive_dir)
    assert (got["Sessions"], got["Files"]) == ("2", "4")
    assert (got["No source left"], got["Shrunk transcripts"]) == ("1", "0")
    assert (got["Archived more than once"], got["No source or copy"]) == ("0", "0")
    raw = sum(r.source_size for r in found.values())
    packed = sum(r.compressed_size for r in found.values())
    assert got["Raw size"] == archive_admin.human_size(raw)
    assert got["Compressed size"] == f"{archive_admin.human_size(packed)} ({raw / packed:.1f}x)"
    assert got["Copy errors"] == "2"
    assert got["Latest error"].endswith(" the latest failure")
    session.write_bytes(session.read_bytes()[:100])  # shrunk: the copy is kept
    idx.db.execute(
        "INSERT INTO sessions (session_id, file_path, indexed_at) VALUES ('never-copied', '/nowhere.jsonl', '')"
    )
    idx.db.commit()
    got = status(monkeypatch, capsys, idx.db_path)
    assert (got["Shrunk transcripts"], got["No source or copy"]) == ("1", "1")


def test_status_counts_duplicate_copies(
    hook_env: None,
    session: Path,
    projects_root: Path,
    archive_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    link = tmp_path / "linked-projects"
    link.symlink_to(projects_root)
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[projects_root, link], archive_dir=archive_dir)
    i.connect()
    try:
        i.index_incremental()
        assert len({r.source_env for r in rows(i).values()}) == 2
    finally:
        i.close()
    got = status(monkeypatch, capsys, tmp_path / "s.db")
    assert (got["Sessions"], got["Files"], got["Archived more than once"]) == ("1", "6", "1")


def test_status_and_verify_ignore_temp_files(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    before = status(monkeypatch, capsys, idx.db_path)
    folder = (archive_dir / row_of(idx, session).archive_path).parent
    (folder / ".tmp-abc123").write_bytes(b"half a copy")
    (folder / SID / ".tmp-def456").write_bytes(b"not gzip")
    (folder / "stray.jsonl.gz.lock").write_bytes(b"")
    assert list(archive_dir.rglob("*.lock"))
    (archive_dir / archive_store.COPY_ERRORS_LOG).write_text("")
    assert status(monkeypatch, capsys, idx.db_path) == before
    code, out = verify(monkeypatch, capsys, idx.db_path)
    assert (code, out) == (0, [summary(ok=3)])


# --- verify ----------------------------------------------------------------------------------


def test_verify_passes_on_a_clean_archive(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=3)])


def test_verify_reports_a_corrupted_copy(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session)
    flip_a_byte(archive_dir / row.archive_path)
    code, out = verify(monkeypatch, capsys, idx.db_path)
    assert code == 1
    assert len(out) == 2 and out[0].startswith(f"unreadable: {row.archive_path} (not valid gzip")
    assert out[1] == summary(ok=2, unreadable=1)


def test_verify_reports_a_missing_copy(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session.parent / SID / "tool-results" / "r1.txt")
    (archive_dir / row.archive_path).unlink()
    assert verify(monkeypatch, capsys, idx.db_path) == (
        1,
        [f"missing: {row.archive_path} (no such file)", summary(ok=2, missing=1)],
    )


def test_verify_reports_an_unreadable_copy(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session)
    copy = archive_dir / row.archive_path
    with copy.open("r+b") as f:  # the same inode, no longer gzip
        f.write(b"not gzip " * (row.compressed_size // 9 + 1))
    code, out = verify(monkeypatch, capsys, idx.db_path)
    assert code == 1
    assert out[0].startswith(f"unreadable: {row.archive_path} (not valid gzip")
    assert out[1:] == [summary(ok=2, unreadable=1)]


def test_verify_counts_a_changed_source_as_pending(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    grow(session, line("not copied yet"))
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=2, pending=1)])


def test_verify_checks_a_multi_member_copy(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    three_members(idx, session, archive_dir)
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=3)])
    # The same size and mtime but other bytes: only the comparison with the source can tell.
    st = session.stat()
    data = bytearray(session.read_bytes())
    data[-3] ^= 0x01
    session.write_bytes(bytes(data))
    os.utime(session, ns=(st.st_atime_ns, st.st_mtime_ns))
    row = row_of(idx, session)
    assert verify(monkeypatch, capsys, idx.db_path) == (
        1,
        [f"mismatch: {row.archive_path} (differs from its unchanged source)", summary(ok=2, mismatched=1)],
    )


def test_verify_detects_a_dropped_member(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    three_members(idx, session, archive_dir)
    move_away(session, tmp_path)  # nothing to compare against but the hash chain
    row = row_of(idx, session)
    data = copy_bytes(archive_dir, row)
    kept = [gzip.compress(m, mtime=0) for m in members_of(data)]
    without = kept[0] + kept[2]
    assert all(members_of(m) for m in (kept[0], kept[2]))  # each remaining member passes its CRC
    with (archive_dir / row.archive_path).open("r+b") as f:
        f.write(without)
        f.truncate()
    set_row(idx, session, compressed_size=len(without), members=2)
    assert verify(monkeypatch, capsys, idx.db_path) == (
        1,
        [f"mismatch: {row.archive_path} (doesn't match its recorded hash chain)", summary(ok=2, mismatched=1)],
    )


def test_verify_counts_a_source_growing_during_the_read_as_pending(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    real = archive_admin.open_copy

    def grows_while_read(r: ArchiveFile, a: Path) -> AbstractContextManager[Iterator[bytes | None]]:
        if r.source_path == str(session):  # a live session writes while verify reads its copy
            grow(session, line("written while verify reads"))
        return real(r, a)

    monkeypatch.setattr(archive_admin, "open_copy", grows_while_read)
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=2, pending=1)])


def test_verify_names_an_unreadable_source(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session)
    session.chmod(0)
    try:
        result = verify(monkeypatch, capsys, idx.db_path)
    finally:
        session.chmod(0o644)
    assert result == (
        1,
        [f"unreadable: {row.archive_path} (its source can't be read: {session})", summary(ok=2, unreadable=1)],
    )


def test_verify_retries_once_when_the_inode_changes(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session)
    copy = archive_dir / row.archive_path
    real = archive_admin.open_copy
    calls: list[int] = []

    def replaced_first(r: ArchiveFile, a: Path) -> AbstractContextManager[Iterator[bytes | None]]:
        if r.source_path == str(session) and not calls:  # a copier replaces it between the row read and the open
            tmp = copy.with_name(".tmp-replacing")
            tmp.write_bytes(copy.read_bytes())
            os.replace(tmp, copy)
            set_row(idx, session, archive_ino=copy.stat().st_ino)
        if r.source_path == str(session):
            calls.append(r.archive_ino)
        return real(r, a)

    monkeypatch.setattr(archive_admin, "open_copy", replaced_first)
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=3)])
    assert calls == [row.archive_ino, copy.stat().st_ino]


def test_verify_repair_recopies_flagged_files_with_an_unchanged_source(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    result = session.parent / SID / "tool-results" / "r1.txt"
    for path in (session, result):
        flip_a_byte(archive_dir / row_of(idx, path).archive_path)
    move_away(result, tmp_path)
    code, out = verify(monkeypatch, capsys, idx.db_path, "--repair")
    assert code == 1
    assert out[2:] == [summary(ok=1, unreadable=2), "Repaired 1 of 2 flagged copies"]
    row = row_of(idx, session)
    assert gzip.decompress(copy_bytes(archive_dir, row)) == session.read_bytes()
    code, out = verify(monkeypatch, capsys, idx.db_path)
    assert code == 1
    assert out[0].startswith(f"unreadable: {row_of(idx, result).archive_path} ")
    assert out[1:] == [summary(ok=2, unreadable=1)]


def test_verify_ignores_bytes_past_the_valid_length(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    grow(archive_dir / row_of(idx, session).archive_path, gzip.compress(b"an unfinished append")[:15])
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=3)])


def test_verify_without_recompress_leaves_the_archive_alone(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    three_members(idx, session, archive_dir)
    flip_a_byte(archive_dir / row_of(idx, session.parent / SID / "tool-results" / "r1.txt").archive_path)
    before = tree(archive_dir)
    db_before = rows(idx)
    assert verify(monkeypatch, capsys, idx.db_path)[0] == 1
    assert tree(archive_dir) == before
    assert rows(idx) == db_before


def test_verify_recompress_leaves_one_member(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    three_members(idx, session, archive_dir)
    before = b"".join(members_of(copy_bytes(archive_dir, row_of(idx, session))))
    assert verify(monkeypatch, capsys, idx.db_path, "--recompress") == (
        0,
        [summary(ok=3), "Recompressed 1 copy"],
    )
    row = row_of(idx, session)
    assert len(members_of(copy_bytes(archive_dir, row))) == row.members == 1
    assert b"".join(members_of(copy_bytes(archive_dir, row))) == before == session.read_bytes()
    assert row.sha256 == hashlib.sha256(before).hexdigest()
    assert verify(monkeypatch, capsys, idx.db_path) == (0, [summary(ok=3)])


@pytest.mark.parametrize("flags", [(), ("--recompress", "--repair")])
def test_status_and_verify_on_a_db_without_the_table(
    flags: tuple[str, ...],
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    idx.db.execute("DROP TABLE archive_files")
    idx.db.execute("PRAGMA user_version = 0")
    idx.db.commit()
    idx.close()
    move_away(session, tmp_path)
    got = status(monkeypatch, capsys, idx.db_path)
    assert (got["Sessions"], got["Files"], got["No source left"], got["No source or copy"]) == ("0", "0", "0", "1")
    assert verify(monkeypatch, capsys, idx.db_path, *flags) == (0, [summary()])
    conn = sqlite3.connect(idx.db_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'archive_files'").fetchone() is None
    finally:
        conn.close()


# --- pruning ---------------------------------------------------------------------------------

KEEPER = "noise-session"  # a live session elsewhere in the projects dir: a dir with no transcripts is never pruned


def copies(archive_dir: Path, sid: str = SID) -> list[Path]:
    """The session's copies (its transcript's and its sidecar files')."""
    return sorted(p for p in archive_dir.rglob("*.gz") if p.name.startswith(sid) or sid in p.parts)


def ours(i: SessionIndexer, sid: str = SID) -> dict[str, ArchiveFile]:
    return {p: r for p, r in rows(i).items() if r.session_id == sid}


def leftovers(archive_dir: Path) -> list[Path]:
    """Files left in the session's folders other than lock files, which prune never deletes (D8)."""
    return [p for p in archive_dir.rglob("*") if p.is_file() and SID in str(p) and not p.name.endswith(".lock")]


def keeper(projects_root: Path) -> Path:
    folder = projects_root / "-Users-testuser-work-live"
    folder.mkdir(exist_ok=True)
    return copy_fixture(KEEPER, folder)


def age(i: SessionIndexer, transcript: Path, days: int = 40) -> None:
    """Make the transcript's copy look last modified `days` ago (last activity is the later of it and end_time)."""
    set_row(i, transcript, source_mtime_ns=time.time_ns() - days * DAY_NS)


def log_lines(archive_dir: Path) -> list[str]:
    return (archive_dir / archive_store.COPY_ERRORS_LOG).read_text().splitlines()


@pytest.fixture
def due(
    hook_env: None,
    tmp_config: Path,
    session: Path,
    projects_root: Path,
    idx: SessionIndexer,
    monkeypatch: pytest.MonkeyPatch,
) -> Path:
    """The fixture session indexed and archived, its copy aged past 30 days, keep_days 30, and a live keeper session
    beside it. The session ended 2026-01-15. Returns its transcript, still in place."""
    keeper(projects_root)
    idx.index_incremental()
    age(idx, session)
    keep_days(tmp_config, monkeypatch, 30)
    return session


def test_prune_deletes_old_copies_without_a_source(
    due: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    move_away(due, tmp_path)
    idx.index_incremental()
    assert ours(idx) == {} and copies(archive_dir) == [] and leftovers(archive_dir) == []
    assert len(ours(idx, KEEPER)) == 1 and archive_dir.is_dir()
    code, out = run(monkeypatch, capsys, idx.db_path, "search", "config.py")
    assert code == 0 and SID[:8] in out


def test_prune_keeps_copies_with_a_source(due: Path, idx: SessionIndexer, archive_dir: Path) -> None:
    idx.backfill_all()
    assert len(ours(idx)) == 3 and len(copies(archive_dir)) == 3


def test_prune_uses_the_transcript_mtime_without_an_end_time(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path
) -> None:
    idx.db.execute("UPDATE sessions SET end_time = NULL")
    idx.db.commit()
    move_away(due, tmp_path)
    age(idx, due, days=10)
    idx.index_incremental()
    assert len(ours(idx)) == 3
    age(idx, due, days=40)
    idx.index_incremental()
    assert ours(idx) == {} and copies(archive_dir) == []


def test_prune_takes_the_later_of_end_time_and_mtime(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path
) -> None:
    move_away(due, tmp_path)
    age(idx, due, days=1)  # an old end time (2026-01-15), but written to a day ago
    idx.index_incremental()
    assert len(ours(idx)) == 3 and len(copies(archive_dir)) == 3


def test_prune_is_per_environment(
    hook_env: None, tmp_config: Path, tmp_path: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots = [tmp_path / name / ".claude" / "projects" for name in ("a", "b")]
    paths = []
    for root in roots:
        (root / PROJECT).mkdir(parents=True)
        paths.append(copy_fixture(SID, root / PROJECT))
        keeper(root)
    keep_days(tmp_config, monkeypatch, 30)
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=roots, archive_dir=archive_dir)
    i.connect()
    try:
        i.index_incremental()
        assert len(ours(i)) == 2
        assert i.db.execute("SELECT file_path FROM sessions WHERE session_id = ?", (SID,)).fetchone()[0] == str(
            paths[1]
        )
        for path in paths:
            age(i, path)
        move_away(paths[0], tmp_path)
        i.index_incremental()
        (kept,) = ours(i).values()
        assert kept.source_env == str(roots[1])
        assert copies(archive_dir) == [archive_dir / kept.archive_path]
    finally:
        i.close()


def test_prune_never_deletes_outside_the_archive_dir(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.jsonl.gz"
    outside.write_bytes(b"not the archive's")
    set_row(idx, due, archive_path="../outside.jsonl.gz")
    move_away(due, tmp_path)
    idx.index_incremental()
    assert outside.read_bytes() == b"not the archive's"
    assert list(ours(idx)) == [str(due)]  # the sidecar files' copies and rows are gone
    log = log_lines(archive_dir)
    assert len(log) == 1 and "../outside.jsonl.gz" in log[0]
    idx.index_incremental()  # the same line isn't logged again
    assert log_lines(archive_dir) == log


@pytest.mark.parametrize("how", ["symlink", "absolute"])
def test_prune_never_follows_a_path_out_of_the_archive(
    how: str, due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.jsonl.gz"
    outside.write_bytes(b"not the archive's")
    row = row_of(idx, due)
    if how == "symlink":  # a link inside the archive whose target is outside it
        link = archive_dir / row.archive_path
        link.unlink()
        link.symlink_to(outside)
    else:
        set_row(idx, due, archive_path=str(outside))
    move_away(due, tmp_path)
    idx.index_incremental()
    assert outside.read_bytes() == b"not the archive's"
    assert list(ours(idx)) == [str(due)]


def test_prune_keeps_a_moved_session(
    due: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    projects_root: Path,
    tmp_config: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tmp_config.unlink()  # no pruning while the session moves
    monkeypatch.setattr(config, "_cached_config", None)
    moved = projects_root / "-Users-testuser-work-renamed"
    shutil.copytree(due.parent, moved)  # the session now lives at a new path in the same environment
    due.unlink()  # the old path is gone; its project folder stays
    shutil.rmtree(due.parent / SID)
    idx.index_incremental()
    new_rows = {p: r for p, r in ours(idx).items() if p.startswith(str(moved))}
    assert len(new_rows) == 3
    keep_days(tmp_config, monkeypatch, 30)
    idx.index_incremental()
    assert {p: r for p, r in ours(idx).items() if p.startswith(str(moved))} == new_rows
    assert all((archive_dir / r.archive_path).is_file() for r in new_rows.values())


def test_prune_keeps_a_session_whose_recorded_transcript_is_live(
    due: Path, idx: SessionIndexer, archive_dir: Path, projects_root: Path, tmp_path: Path
) -> None:
    live = projects_root / "-Users-testuser-work-new" / f"{SID}.jsonl"
    live.parent.mkdir()
    live.write_bytes(due.read_bytes())
    idx.db.execute("UPDATE sessions SET file_path = ? WHERE session_id = ?", (str(live), SID))
    idx.db.commit()
    move_away(due, tmp_path)
    archive_admin.prune(idx.db, archive_dir, 30)  # straight after a move, before any pass has copied the new path
    assert len(ours(idx)) == 3 and len(copies(archive_dir)) == 3


def test_prune_reads_each_environments_own_end_time(
    hook_env: None, tmp_config: Path, tmp_path: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots = [tmp_path / name / ".claude" / "projects" for name in ("a", "b")]
    paths = []
    for root in roots:
        (root / PROJECT).mkdir(parents=True)
        paths.append(copy_fixture(SID, root / PROJECT))
        keeper(root)
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=roots, archive_dir=archive_dir)
    i.connect()
    try:
        i.index_incremental()
        recorded = i.db.execute("SELECT file_path FROM sessions WHERE session_id = ?", (SID,)).fetchone()[0]
        assert recorded == str(paths[1])
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        i.db.execute("UPDATE sessions SET end_time = ? WHERE session_id = ?", (now, SID))
        i.db.commit()
        for path in paths:
            age(i, path)  # b's recent end time isn't a's
            move_away(path, tmp_path / path.parts[-5])
        keep_days(tmp_config, monkeypatch, 30)
        i.index_incremental()
        assert [r.source_env for r in ours(i).values()] == [str(roots[1])]
    finally:
        i.close()


def test_prune_skips_an_unreachable_projects_dir(
    due: Path, idx: SessionIndexer, archive_dir: Path, projects_root: Path, tmp_path: Path
) -> None:
    before = rows(idx)
    projects_root.rename(tmp_path / "unmounted")  # every session in it looks gone
    for _ in range(2):
        idx.index_incremental()
    assert rows(idx) == before and len(copies(archive_dir)) == 3
    log = log_lines(archive_dir)  # one line, not one per pass
    assert len(log) == 1 and f"{projects_root}: projects dir can't be reached" in log[0]


def test_prune_skips_a_projects_dir_with_no_transcripts(
    due: Path, idx: SessionIndexer, archive_dir: Path, projects_root: Path, tmp_path: Path
) -> None:
    before = rows(idx)
    for folder in list(projects_root.iterdir()):  # present but empty, as a mount point without its volume
        shutil.move(folder, tmp_path / folder.name)
    idx.index_incremental()
    assert rows(idx) == before
    log = log_lines(archive_dir)
    assert len(log) == 1 and f"{projects_root}: projects dir holds no transcripts" in log[0]


def test_prune_skips_a_session_whose_project_folder_is_gone(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path
) -> None:
    before = ours(idx)
    shutil.move(due.parent, tmp_path / "deleted-project")
    for _ in range(2):
        idx.index_incremental()
    assert ours(idx) == before
    log = log_lines(archive_dir)
    assert len(log) == 1 and f"{SID}: its project folder is gone" in log[0]


def test_prune_skips_a_missing_archive_dir(due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path) -> None:
    before = rows(idx)
    move_away(due, tmp_path)
    shutil.move(archive_dir, tmp_path / "unmounted-archive")
    assert archive_admin.prune(idx.db, archive_dir, 30) == [f"{archive_dir}: archive dir missing; nothing pruned"]
    assert rows(idx) == before and not archive_dir.exists()


def test_prune_skips_a_session_whose_source_cant_be_checked(
    due: Path, idx: SessionIndexer, archive_dir: Path, project_dir: Path, projects_root: Path
) -> None:
    other = copy_fixture(OTHER, projects_root / "-Users-testuser-work-live")
    idx.index_incremental()  # copies the aged session afresh, so age both
    age(idx, due)
    age(idx, other)
    other.unlink()  # gone, and due: pruned even though the other session can't be checked
    project_dir.chmod(0)  # stat on the transcript now raises PermissionError
    try:
        idx.index_incremental()
    finally:
        project_dir.chmod(0o755)
    assert ours(idx, OTHER) == {} and len(ours(idx)) == 3
    log = log_lines(archive_dir)
    assert len(log) == 1 and f"{SID}: a transcript's source can't be checked" in log[0]


def test_prune_keeps_a_copy_replaced_under_it(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    move_away(due, tmp_path)
    row = row_of(idx, due)
    real = archive_store.file_lock

    @contextmanager
    def copier_lands_first(copy: Path) -> Iterator[None]:
        if copy.name == f"{SID}.jsonl.gz":  # a copier replaces the copy and its row just before the prune's lock
            set_row(idx, due, archive_ino=row.archive_ino + 1, archived_at="later")
        with real(copy):
            yield

    monkeypatch.setattr(archive_admin, "file_lock", copier_lands_first)
    idx.index_incremental()
    assert list(ours(idx)) == [str(due)] and copies(archive_dir) == [archive_dir / row.archive_path]


def test_prune_deletes_only_unchanged_rows(
    due: Path, idx: SessionIndexer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    move_away(due, tmp_path)
    real = archive_admin.delete_rows

    def copier_lands_between(conn: sqlite3.Connection, gone: list[ArchiveFile]) -> None:
        set_row(idx, due, source_size=1, archived_at="later")  # after the unlink, before the deletes
        real(conn, gone)

    monkeypatch.setattr(archive_admin, "delete_rows", copier_lands_between)
    idx.index_incremental()
    assert list(ours(idx)) == [str(due)]


def test_prune_retries_after_a_crash(
    due: Path, idx: SessionIndexer, archive_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    move_away(due, tmp_path)
    real = archive_admin.delete_rows

    def crash(*_a: object) -> None:
        raise RuntimeError("killed before the row deletes")

    monkeypatch.setattr(archive_admin, "delete_rows", crash)
    idx.index_incremental()
    assert len(ours(idx)) == 3 and copies(archive_dir) == []  # files unlinked first; the rows are left
    assert "killed before the row deletes" in log_lines(archive_dir)[-1]
    monkeypatch.setattr(archive_admin, "delete_rows", real)
    idx.index_incremental()
    assert ours(idx) == {} and leftovers(archive_dir) == []


def test_no_pruning_without_the_setting(
    hook_env: None, session: Path, idx: SessionIndexer, archive_dir: Path, projects_root: Path, tmp_path: Path
) -> None:
    keeper(projects_root)
    idx.index_incremental()
    age(idx, session)
    before = rows(idx)
    move_away(session, tmp_path)
    idx.index_incremental()
    idx.backfill_all()
    assert rows(idx) == before and len(copies(archive_dir)) == 3


def test_one_sessions_failure_doesnt_stop_the_prune(
    due: Path,
    idx: SessionIndexer,
    archive_dir: Path,
    projects_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = copy_fixture(OTHER, projects_root / "-Users-testuser-work-live")
    idx.index_incremental()
    for path in (due, other):
        age(idx, path)
        move_away(path, tmp_path)
    real = archive_admin.delete_rows
    calls: list[int] = []

    def first_fails(conn: sqlite3.Connection, gone: list[ArchiveFile]) -> None:
        calls.append(len(gone))
        if len(calls) == 1:
            raise RuntimeError("the first session's deletes fail")
        real(conn, gone)

    monkeypatch.setattr(archive_admin, "delete_rows", first_fails)
    idx.index_incremental()
    assert len(calls) == 2 and ours(idx, OTHER) == {} and len(ours(idx)) == 3
    assert "the first session's deletes fail" in log_lines(archive_dir)[-1]
