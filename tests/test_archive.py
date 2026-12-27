"""The raw archive (A1): byte-exact gzip copies of every session file, kept current by every index pass.

Every test uses a tmp projects dir, a tmp DB and a tmp archive_dir; the expected hash values come from the
literal formula in design D3, never from the implementation."""

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
import zlib
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from session_index import archive, archive_admin, archive_spawn, config, records, topic_capture
from session_index.indexer import SessionIndexer
from tests.conftest import FIXTURES_DIR, REAL_ARCHIVE, RUN_STARTED, copy_fixture

SID = "basic-session"
PROJECT = "-Users-testuser-work-demo-project"


@pytest.fixture
def archive_dir(tmp_path: Path) -> Path:
    return tmp_path / "archive"


@pytest.fixture
def idx(tmp_path: Path, projects_root: Path, archive_dir: Path) -> Iterator[SessionIndexer]:
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[projects_root], archive_dir=archive_dir)
    i.connect()
    yield i
    i.close()


def line(text: str) -> bytes:
    entry = {"type": "user", "message": {"role": "user", "content": text}, "timestamp": "2026-03-01T10:30:00Z"}
    return (json.dumps(entry) + "\n").encode()


def grow(path: Path, data: bytes) -> None:
    with path.open("ab") as f:
        f.write(data)


def add_session(project_dir: Path, pad: int = 0) -> Path:
    """A fixture transcript (padded with one long line), a subagent transcript and a tool result."""
    transcript = copy_fixture(SID, project_dir)
    if pad:
        grow(transcript, line("x" * pad))
    side = project_dir / SID
    (side / "subagents").mkdir(parents=True)
    (side / "subagents" / "agent-a1.jsonl").write_bytes(line("subagent prompt"))
    (side / "tool-results").mkdir()
    (side / "tool-results" / "r1.txt").write_bytes(b"result one\n" * 20)
    return transcript


@pytest.fixture
def session(project_dir: Path) -> Path:
    return add_session(project_dir, pad=6000)


def rows(i: SessionIndexer) -> dict[str, records.ArchiveFile]:
    cursor = i.db.execute("SELECT * FROM archive_files")
    return {r.source_path: r for r in records.rows_as(records.ArchiveFile, cursor)}


def row_of(i: SessionIndexer, path: Path) -> records.ArchiveFile:
    return rows(i)[str(path)]


def copy_bytes(archive_dir: Path, row: records.ArchiveFile) -> bytes:
    """The copy's valid bytes (up to compressed_size)."""
    return (archive_dir / row.archive_path).read_bytes()[: row.compressed_size]


def members_of(data: bytes) -> list[bytes]:
    """Each gzip member's decompressed bytes, split with zlib directly."""
    out = []
    while data:
        d = zlib.decompressobj(31)
        out.append(d.decompress(data))
        assert d.eof
        data = d.unused_data
    return out


def expected_chain(members: list[bytes]) -> str:
    """H1 = sha256(d1), Hk = sha256(Hk-1 || sha256(dk)), lowercase hex (design D3)."""
    h = hashlib.sha256(members[0]).digest()
    for d in members[1:]:
        h = hashlib.sha256(h + hashlib.sha256(d).digest()).digest()
    return h.hex()


def sweep(i: SessionIndexer, transcript: Path, archive_dir: Path) -> list[str]:
    return archive.sweep_session(i.db, transcript, str(transcript.parent.parent), archive_dir)


def tree(root: Path) -> dict[str, tuple[bytes, int]]:
    return {str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


Spawn = tuple[list[str], dict[str, object]]


@pytest.fixture
def hook_env(tmp_path: Path, projects_root: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The hooks' config: the tmp projects dir, the idx fixture's DB, the tmp archive and topics dirs."""
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(projects_root))
    monkeypatch.setenv("SESSION_INDEX_DB", str(tmp_path / "s.db"))
    monkeypatch.setenv("SESSION_INDEX_ARCHIVE", str(archive_dir))
    monkeypatch.setenv("SESSION_INDEX_TOPICS", str(tmp_path / "topics"))
    monkeypatch.setattr(config, "_cached_config", None)
    monkeypatch.setattr(topic_capture, "STATE_FILE", tmp_path / "topic-capture-state.json")


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch, real_copier: None) -> list[Spawn]:
    """Capture spawn_copy's Popen call and run its command in the foreground, checking the copier is silent."""
    calls: list[Spawn] = []
    real = archive_spawn.Popen

    def foreground(cmd: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        calls.append((cmd, kwargs))
        proc = real(cmd, env=kwargs["env"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert proc.communicate(timeout=60) == (b"", b"")
        return proc

    monkeypatch.setattr(archive_spawn, "Popen", foreground)
    return calls


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch, real_copier: None) -> Iterator[list[subprocess.Popen[bytes]]]:
    """The real Popens spawn_copy starts, for tests to wait on; any still running at teardown is killed."""
    procs: list[subprocess.Popen[bytes]] = []
    real = archive_spawn.Popen

    def recording(cmd: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        procs.append(real(cmd, **kwargs))  # type: ignore[call-overload]
        return procs[-1]

    monkeypatch.setattr(archive_spawn, "Popen", recording)
    yield procs
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=60)


def arg(cmd: list[str], flag: str) -> str:
    """A `--flag=value` option's value, or (for "--") the transcript after it."""
    if flag == "--":
        return cmd[cmd.index("--") + 1]
    [value] = [a.removeprefix(f"{flag}=") for a in cmd if a.startswith(f"{flag}=")]
    return value


def patch_lock(monkeypatch: pytest.MonkeyPatch, before: Callable[[], None], *, inside: bool = False) -> list[int]:
    """Run `before` once, at the first file_lock: just before taking it, or (inside) just after."""
    real = archive.file_lock
    calls: list[int] = []

    @contextmanager
    def wrapped(copy: Path) -> Iterator[None]:
        first = not calls
        calls.append(1)
        if first and not inside:
            before()
        with real(copy):
            if first and inside:
                before()
            yield

    monkeypatch.setattr(archive, "file_lock", wrapped)
    return calls


# --- what is archived ----------------------------------------------------------------


def test_index_pass_archives_transcript_and_sidecar_files(
    idx: SessionIndexer, session: Path, projects_root: Path, archive_dir: Path
) -> None:
    idx.index_incremental()
    found = rows(idx)
    side = session.parent / SID
    sources = [session, side / "subagents" / "agent-a1.jsonl", side / "tool-results" / "r1.txt"]
    assert sorted(found) == sorted(str(p) for p in sources)
    env = f"{projects_root.parent.name}-{hashlib.sha256(str(projects_root).encode()).hexdigest()[:8]}"
    assert found[str(session)].archive_path == f"{env}/{PROJECT}/{SID}.jsonl.gz"
    assert found[str(sources[2])].archive_path == f"{env}/{PROJECT}/{SID}/tool-results/r1.txt.gz"
    for path in sources:
        row = found[str(path)]
        assert gzip.decompress((archive_dir / row.archive_path).read_bytes()) == path.read_bytes()
        assert (row.session_id, row.source_env, row.members) == (SID, str(projects_root), 1)
        assert row.is_transcript == (path == session)


def test_project_memory_is_not_archived(
    idx: SessionIndexer, session: Path, project_dir: Path, archive_dir: Path
) -> None:
    (project_dir / "memory").mkdir()
    (project_dir / "memory" / "MEMORY.md").write_text("- a note\n")
    idx.index_incremental()
    assert not [p for p in rows(idx) if "/memory/" in p]
    assert not [p for p in archive_dir.rglob("*") if "memory" in p.parts]


def test_sources_are_never_changed(
    idx: SessionIndexer,
    session: Path,
    projects_root: Path,
    archive_dir: Path,
    hook_env: None,
    spawned: list[Spawn],
    capsys: pytest.CaptureFixture[str],
) -> None:
    before = tree(projects_root)
    idx.backfill_all()
    idx.index_incremental()
    grow(session, line("later"))
    after_growth = tree(projects_root)
    idx.index_incremental(force=True)
    idx.backfill_all(force=True)
    assert set(before) == set(after_growth)
    assert tree(projects_root) == after_growth
    grow(session, line("before the hooks"))
    before_hooks = tree(projects_root)
    topic_capture.handle_pre_compact(SID)
    topic_capture.handle_session_end(SID)
    assert len(spawned) == 2
    assert tree(projects_root) == before_hooks
    grow(session, line("before verify"))
    gone = copy_fixture("events-session", session.parent)
    idx.index_incremental()  # the copy gains members to recompress, and the second session is archived
    gone.unlink()  # its source is gone, so the prune below deletes its copy
    (archive_dir / row_of(idx, session).archive_path).write_bytes(b"damaged, for --repair to recopy")
    before_admin = tree(projects_root)
    assert archive_admin.verify(idx.db_path, archive_dir) == 1
    assert archive_admin.verify(idx.db_path, archive_dir, recompress=True, repair=True) == 0  # all repaired
    assert archive_admin.verify(idx.db_path, archive_dir, recompress=True) == 0
    idx.db.execute("UPDATE sessions SET end_time = '2000-01-01T00:00:00Z'")
    idx.db.execute("UPDATE archive_files SET source_mtime_ns = 0")  # last activity is the later of the two
    idx.db.commit()
    assert archive_admin.prune(idx.db, archive_dir, 1) == []  # both due by age; only the gone one is pruned
    assert len(rows(idx)) == 3 and all(r.session_id == SID for r in rows(idx).values())
    assert tree(projects_root) == before_admin
    capsys.readouterr()


def test_unchanged_files_are_not_copied_again(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    first = rows(idx)
    copies = {p: (archive_dir / r.archive_path).stat() for p, r in first.items()}
    idx.index_incremental()
    assert rows(idx) == first
    for p, r in first.items():
        st = (archive_dir / r.archive_path).stat()
        assert (st.st_ino, st.st_mtime_ns, st.st_size) == (copies[p].st_ino, copies[p].st_mtime_ns, copies[p].st_size)


# --- appends, full copies and the shrink rule ---------------------------------------------


class _Tracked:
    """A file whose reads are logged as (offset, length)."""

    def __init__(self, f, log: list[tuple[int, int]]) -> None:
        self._f, self._log = f, log

    def read(self, n: int = -1) -> bytes:
        pos = self._f.tell()
        data = self._f.read(n)
        self._log.append((pos, len(data)))
        return data

    def __enter__(self) -> "_Tracked":
        return self

    def __exit__(self, *exc: object) -> None:
        self._f.close()

    def __getattr__(self, name: str) -> object:
        return getattr(self._f, name)


def test_grown_transcript_appends_one_member(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx.index_incremental()
    old_size = session.stat().st_size
    assert old_size > 2 * 4096
    grow(session, line("resumed"))
    reads: list[tuple[int, int]] = []

    def tracking_open(file: object, mode: str = "r", *args: object, **kwargs: object) -> object:
        f = open(file, mode, *args, **kwargs)  # noqa: SIM115
        return _Tracked(f, reads) if Path(str(file)) == session else f

    monkeypatch.setattr(archive, "open", tracking_open, raising=False)
    idx.index_incremental()
    monkeypatch.undo()
    row = row_of(idx, session)
    data = copy_bytes(archive_dir, row)
    assert len(members_of(data)) == row.members == 2
    assert b"".join(members_of(data)) == session.read_bytes()
    assert row.source_size == session.stat().st_size
    assert reads and min(pos for pos, _ in reads) >= old_size - 4096
    assert sum(n for _, n in reads) <= 4096 + (session.stat().st_size - old_size)


def test_rewritten_transcript_gets_a_full_copy(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    data = bytearray(session.read_bytes())
    data[-100] = ord("y") if data[-100] != ord("y") else ord("z")
    session.write_bytes(bytes(data) + line("appended after a rewrite"))
    idx.index_incremental()
    row = row_of(idx, session)
    assert row.members == 1
    assert gzip.decompress(copy_bytes(archive_dir, row)) == session.read_bytes()


def test_subagent_transcript_appends_one_member(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    agent = session.parent / SID / "subagents" / "agent-a1.jsonl"
    idx.index_incremental()
    grow(agent, line("more subagent work"))
    idx.index_incremental()
    row = row_of(idx, agent)
    assert row.members == 2
    assert b"".join(members_of(copy_bytes(archive_dir, row))) == agent.read_bytes()


def test_sidecar_change_gets_a_full_copy(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    result = session.parent / SID / "tool-results" / "r1.txt"
    idx.index_incremental()
    grow(result, b"more output\n")
    idx.index_incremental()
    row = row_of(idx, result)
    assert row.members == 1
    assert gzip.decompress(copy_bytes(archive_dir, row)) == result.read_bytes()


def test_sidecar_rewritten_shorter_updates_normally(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    result = session.parent / SID / "tool-results" / "r1.txt"
    idx.index_incremental()
    result.write_bytes(b"short\n")
    idx.index_incremental()
    row = row_of(idx, result)
    assert (row.members, row.source_size) == (1, 6)
    assert gzip.decompress(copy_bytes(archive_dir, row)) == b"short\n"


def test_hash_chain_matches_a_recomputation(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    grow(session, line("second"))
    idx.index_incremental()
    grow(session, line("third"))
    idx.index_incremental()
    row = row_of(idx, session)
    members = members_of(copy_bytes(archive_dir, row))
    assert len(members) == row.members == 3
    assert b"".join(members) == session.read_bytes()
    assert row.sha256 == expected_chain(members)
    result = session.parent / SID / "tool-results" / "r1.txt"
    assert row_of(idx, result).sha256 == hashlib.sha256(result.read_bytes()).hexdigest()


def test_failed_append_is_truncated(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    before = row_of(idx, session)
    copy = archive_dir / before.archive_path
    grow(session, line("first growth"))
    holder = sqlite3.connect(idx.db_path)
    holder.execute("BEGIN IMMEDIATE")
    idx.db.execute("PRAGMA busy_timeout=0")
    problems = sweep(idx, session, archive_dir)
    holder.rollback()
    holder.close()
    idx.db.execute("PRAGMA busy_timeout=5000")
    assert problems
    assert row_of(idx, session) == before
    assert copy.stat().st_size > before.compressed_size  # wrote, didn't commit

    assert sweep(idx, session, archive_dir) == []
    row = row_of(idx, session)
    assert copy.stat().st_size == row.compressed_size
    assert len(members_of(copy.read_bytes())) == row.members == 2
    assert b"".join(members_of(copy.read_bytes())) == session.read_bytes()


def test_crash_after_replace_gets_a_full_copy(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    copy = archive_dir / row_of(idx, session).archive_path
    stand_in = copy.with_name("stand-in")
    shutil.copyfile(copy, stand_in)
    os.replace(stand_in, copy)  # a replace whose row update never ran
    grow(session, line("after the crash"))
    idx.index_incremental()
    row = row_of(idx, session)
    assert row.members == 1
    assert row.archive_ino == copy.stat().st_ino
    assert gzip.decompress(copy_bytes(archive_dir, row)) == session.read_bytes()


def test_full_copy_fsyncs_before_replace(idx: SessionIndexer, session: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(fd: int) -> None:
        events.append("fsync dir" if stat.S_ISDIR(os.fstat(fd).st_mode) else "fsync file")
        real_fsync(fd)

    def replace(src: object, dst: object) -> None:
        events.append("replace")
        real_replace(src, dst)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)
    idx.index_incremental()
    monkeypatch.undo()
    assert events == ["fsync file", "replace", "fsync dir"] * 3


def test_shrunk_transcript_keeps_its_copy(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    original = session.read_bytes()
    before = row_of(idx, session)
    session.write_bytes(original[: len(original) // 2])
    idx.index_incremental()
    assert row_of(idx, session) == before
    assert gzip.decompress(copy_bytes(archive_dir, before)) == original


def test_interrupted_copy_keeps_the_old_one(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = session.parent / SID / "tool-results" / "r1.txt"
    idx.index_incremental()
    before = row_of(idx, result)
    copy = archive_dir / before.archive_path
    old_copy = copy.read_bytes()
    result.write_bytes(b"rewritten\n" * 50)

    def boom(self: object, data: object) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(gzip.GzipFile, "write", boom)
    problems = sweep(idx, session, archive_dir)
    monkeypatch.undo()
    assert problems and "disk full" in problems[0]
    assert (copy.read_bytes(), row_of(idx, result)) == (old_copy, before)
    assert not [p for p in archive_dir.rglob(".tmp-*")]
    assert sweep(idx, session, archive_dir) == []
    assert gzip.decompress(copy.read_bytes()) == result.read_bytes()


def test_interleaved_copies_land_once(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = session.parent / SID / "tool-results" / "r1.txt"
    idx.index_incremental()
    result.write_bytes(b"version two\n")  # the outer copy reads this, then waits for the lock
    inner_ino: list[int] = []

    def other_copy_lands_first() -> None:
        result.write_bytes(b"version three, longer\n")
        assert sweep(idx, session, archive_dir) == []  # started from the same row; lands version three
        inner_ino.append((archive_dir / row_of(idx, result).archive_path).stat().st_ino)

    calls = patch_lock(monkeypatch, other_copy_lands_first)
    assert sweep(idx, session, archive_dir) == []
    monkeypatch.undo()
    assert len(calls) == 2
    row = row_of(idx, result)
    assert gzip.decompress(copy_bytes(archive_dir, row)) == b"version three, longer\n"
    assert row.archive_ino == inner_ino[0] == (archive_dir / row.archive_path).stat().st_ino
    assert not [p for p in archive_dir.rglob(".tmp-*")]
    idx.index_incremental()
    assert row_of(idx, result) == row


def test_racing_appends_land_once(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx.index_incremental()
    grow(session, line("grown once"))
    patch_lock(monkeypatch, lambda: sweep(idx, session, archive_dir))
    sweep(idx, session, archive_dir)
    monkeypatch.undo()
    row = row_of(idx, session)
    members = members_of((archive_dir / row.archive_path).read_bytes())
    assert len(members) == row.members == 2
    assert b"".join(members) == session.read_bytes()


def test_copy_past_64_members_is_recompressed(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    for n in range(63):
        grow(session, line(f"turn {n}"))
        assert sweep(idx, session, archive_dir) == []
    assert row_of(idx, session).members == 64
    grow(session, line("the 65th member"))
    assert sweep(idx, session, archive_dir) == []
    row = row_of(idx, session)
    members = members_of((archive_dir / row.archive_path).read_bytes())
    assert len(members) == row.members == 1
    assert members[0] == session.read_bytes()
    assert row.sha256 == hashlib.sha256(session.read_bytes()).hexdigest()


def test_recompress_keeps_a_copy_whose_chain_mismatches(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    for n in range(63):
        grow(session, line(f"turn {n}"))
        sweep(idx, session, archive_dir)
    idx.db.execute("UPDATE archive_files SET sha256 = ? WHERE source_path = ?", ("0" * 64, str(session)))
    idx.db.commit()
    grow(session, line("the 65th member"))
    problems = sweep(idx, session, archive_dir)
    row = row_of(idx, session)
    assert row.members == 65
    assert len(members_of((archive_dir / row.archive_path).read_bytes())) == 65
    assert len(problems) == 1 and row.archive_path in problems[0]


def test_file_io_holds_no_db_lock(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx.index_incremental()
    (session.parent / SID / "tool-results" / "r1.txt").write_bytes(b"changed\n")
    wrote: list[bool] = []

    def other_writer() -> None:
        other = sqlite3.connect(idx.db_path, timeout=0)
        other.execute("BEGIN IMMEDIATE")
        other.execute("CREATE TABLE probe (x)")
        other.commit()
        other.close()
        wrote.append(True)

    patch_lock(monkeypatch, other_writer, inside=True)
    assert sweep(idx, session, archive_dir) == []
    assert wrote == [True]


# --- the archive dir -----------------------------------------------------------------------


def test_moved_archive_dir_is_refilled(
    tmp_path: Path, idx: SessionIndexer, session: Path, projects_root: Path, archive_dir: Path
) -> None:
    idx.index_incremental()
    first = rows(idx)
    moved = tmp_path / "moved-archive"
    other = SessionIndexer(db_path=idx.db_path, projects_dirs=[projects_root], archive_dir=moved)
    other.connect()
    try:
        other.index_incremental()
        for path, row in rows(other).items():
            assert not row.archive_path.startswith("/")
            assert row.archive_path == first[path].archive_path
            assert gzip.decompress((moved / row.archive_path).read_bytes()) == Path(path).read_bytes()
        shutil.rmtree(moved)
        other.index_incremental()
        for path, row in rows(other).items():
            assert gzip.decompress((moved / row.archive_path).read_bytes()) == Path(path).read_bytes()
    finally:
        other.close()


def test_same_env_name_does_not_collide(tmp_path: Path, archive_dir: Path) -> None:
    dirs = [tmp_path / name / ".claude" / "projects" for name in ("a", "b")]
    for n, projects in enumerate(dirs):
        project = projects / PROJECT
        project.mkdir(parents=True)
        grow(copy_fixture(SID, project), line(f"environment {n}"))
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=dirs, archive_dir=archive_dir)
    i.connect()
    try:
        i.index_incremental()
        found = rows(i)
        transcripts = [projects / PROJECT / f"{SID}.jsonl" for projects in dirs]
        folders = {found[str(t)].archive_path.split("/")[0] for t in transcripts}
        assert len(folders) == 2 and all(f.startswith("claude-") for f in folders)
        for t in transcripts:
            assert gzip.decompress((archive_dir / found[str(t)].archive_path).read_bytes()) == t.read_bytes()
    finally:
        i.close()


def test_sweep_removes_stale_temp_files(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    project_copy = (archive_dir / row_of(idx, session).archive_path).parent
    results_copy = project_copy / SID / "tool-results"
    hour_ago = time.time() - 3700
    stale = [project_copy / ".tmp-stale1", results_copy / ".tmp-stale2"]
    for p in stale:
        p.write_bytes(b"partial")
        os.utime(p, (hour_ago, hour_ago))
    fresh = project_copy / ".tmp-fresh"
    fresh.write_bytes(b"in progress")
    orphan = results_copy / "gone.txt.gz"
    orphan.write_bytes(gzip.compress(b"a pruned file"))
    idx.index_incremental()
    assert [p.exists() for p in stale] == [False, False]
    assert fresh.exists()
    assert not orphan.exists()
    assert (results_copy / "r1.txt.gz").exists()


def test_archive_files_are_private(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    paths = [archive_dir, *archive_dir.rglob("*")]
    assert {stat.S_IMODE(p.stat().st_mode) for p in paths if p.is_dir()} == {0o700}
    assert {stat.S_IMODE(p.stat().st_mode) for p in paths if p.is_file()} == {0o600}


def test_sidecar_walk_skips_symlinks_and_special_files(idx: SessionIndexer, session: Path, tmp_path: Path) -> None:
    side = session.parent / SID
    (side / "link.txt").symlink_to(side / "tool-results" / "r1.txt")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("not a session file")
    (side / "linked-dir").symlink_to(outside)
    os.mkfifo(side / "pipe")
    idx.index_incremental()
    names = sorted(Path(p).name for p in rows(idx))
    assert names == sorted([f"{SID}.jsonl", "agent-a1.jsonl", "r1.txt"])


def test_real_archive_is_untouched() -> None:
    """Moved to the end of the run by conftest. Live A1 activity may write to the real archive during the run, so
    this checks only that nothing written since the run started came from a test: no path naming a fixture
    session id, and no env folder named for a pytest tmp dir."""
    if not REAL_ARCHIVE.exists():
        return
    ids = {p.stem for p in FIXTURES_DIR.glob("*.jsonl")}
    recent = [p.relative_to(REAL_ARCHIVE) for p in REAL_ARCHIVE.rglob("*") if p.lstat().st_mtime >= RUN_STARTED]
    from_tests = [
        r
        for r in recent
        if r.parts[0].startswith(("test_", "pytest-")) or any(n.startswith(tuple(ids)) for n in r.parts)
    ]
    assert from_tests == []


# --- robustness: the archive never breaks indexing ------------------------------------------


def test_replaced_copy_with_unchanged_source_is_recopied(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.index_incremental()
    copy = archive_dir / row_of(idx, session).archive_path
    stand_in = copy.with_name("stand-in")
    stand_in.write_bytes(gzip.compress(b"not the row's copy"))
    os.replace(stand_in, copy)  # e.g. a row-less hook copier's replace; the source is unchanged
    assert sweep(idx, session, archive_dir) == []
    row = row_of(idx, session)
    assert row.archive_ino == copy.stat().st_ino
    with archive.open_copy(row, archive_dir) as stream:
        assert b"".join(c for c in stream if c is not None) == session.read_bytes()


def test_malformed_row_is_a_problem_not_an_error(
    idx: SessionIndexer, session: Path, archive_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    idx.index_incremental()
    idx.db.execute("UPDATE archive_files SET sha256 = 'not hex' WHERE source_path = ?", (str(session),))
    idx.db.commit()
    grow(session, line("grown"))
    capsys.readouterr()
    stats = idx.index_incremental()
    assert (stats["indexed"], stats["errors"]) == (1, 0)
    assert capsys.readouterr() == ("", "")
    log = (archive_dir / ".copy-errors.log").read_text().splitlines()
    assert len(log) == 1 and str(session) in log[0] and "ValueError" in log[0]


def test_pass_problems_go_to_the_copy_errors_log(archive_dir: Path) -> None:
    archive.log_problems(archive_dir, [f"problem {n}\nsecond line" for n in range(150)])
    archive.log_problems(archive_dir, [f"later {n}" for n in range(60)])
    log = (archive_dir / ".copy-errors.log").read_text().splitlines()
    assert len(log) == 200
    assert log[0].endswith("problem 10 second line")
    assert log[-1].endswith("later 59")
    assert all(len(ln.split(" ", 1)[0]) == len("2026-12-19T10:00:00") for ln in log)


def test_append_cut_back_when_the_row_changes_before_commit(
    idx: SessionIndexer, session: Path, archive_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    idx.index_incremental()
    before = row_of(idx, session)
    copy = archive_dir / before.archive_path
    grow(session, line("grown"))
    real_fsync = os.fsync

    def fsync_then_another_writer(fd: int) -> None:
        real_fsync(fd)
        other = sqlite3.connect(idx.db_path)
        other.execute("UPDATE archive_files SET archived_at = 'x', source_mtime_ns = source_mtime_ns + 1")
        other.commit()
        other.close()

    monkeypatch.setattr(os, "fsync", fsync_then_another_writer)
    assert sweep(idx, session, archive_dir) == []
    monkeypatch.undo()
    assert copy.stat().st_size == before.compressed_size
    assert row_of(idx, session).members == 1


def test_pass_without_the_table_skips_the_sweep(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    idx.db.execute("DROP TABLE archive_files")
    idx.db.commit()
    assert sweep(idx, session, archive_dir) == []
    assert not archive_dir.exists()
    assert archive.sweep_session(None, session, str(session.parent.parent), archive_dir) == []  # the copier's mode
    assert (archive_dir / archive.env_folder(str(session.parent.parent)) / PROJECT / f"{SID}.jsonl.gz").exists()


# --- the hooks' background copy ------------------------------------------------------------


@pytest.fixture
def no_reindex(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stub the SessionEnd re-index (it sweeps too), so only the hook's copier archives."""
    calls: list[str] = []
    monkeypatch.setattr(topic_capture, "trigger_full_index", lambda sid, _path: calls.append(sid))
    return calls


def test_session_end_spawns_the_copy_before_reindex(
    session: Path, hook_env: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, real_copier: None
) -> None:
    topics = tmp_path / "topics"
    topics.mkdir()
    (topics / f"{SID}.txt").write_text("old topic")
    events: list[str] = []

    def fake_popen(cmd: list[str], **kwargs: object) -> object:
        assert not (topics / f"{SID}.txt").exists()  # cleanup came first
        events.append("spawn")
        return object()

    monkeypatch.setattr(archive_spawn, "Popen", fake_popen)
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *_a, **_k: events.append("topic"))
    monkeypatch.setattr(topic_capture, "trigger_full_index", lambda *_a: events.append("reindex"))
    topic_capture.handle_session_end(SID)
    assert events == ["spawn", "topic", "reindex"]


def test_session_end_hook_archives_its_session(
    idx: SessionIndexer, session: Path, archive_dir: Path, hook_env: None, spawned: list[Spawn], no_reindex: list[str]
) -> None:
    topic_capture.handle_session_end(SID)
    assert no_reindex == [SID]
    assert len(spawned) == 1 and "--transcript-only" not in spawned[0][0]
    side = session.parent / SID
    sources = [session, side / "subagents" / "agent-a1.jsonl", side / "tool-results" / "r1.txt"]
    found = rows(idx)
    assert sorted(found) == sorted(str(p) for p in sources)
    for path in sources:
        assert gzip.decompress((archive_dir / found[str(path)].archive_path).read_bytes()) == path.read_bytes()


def test_pre_compact_copies_only_the_transcript(
    idx: SessionIndexer, session: Path, archive_dir: Path, hook_env: None, spawned: list[Spawn]
) -> None:
    topic_capture.handle_pre_compact(SID)
    assert len(spawned) == 1 and "--transcript-only" in spawned[0][0]
    assert list(rows(idx)) == [str(session)]
    copies = [p for p in archive_dir.rglob("*.gz")]
    assert [p.name for p in copies] == [f"{SID}.jsonl.gz"]
    assert gzip.decompress(copies[0].read_bytes()) == session.read_bytes()


def test_pre_compact_spawns_without_a_topic(
    idx: SessionIndexer, project_dir: Path, hook_env: None, spawned: list[Spawn], monkeypatch: pytest.MonkeyPatch
) -> None:
    transcript = project_dir / "quiet.jsonl"
    transcript.write_bytes(line("ok"))
    topics: list[object] = []
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *a, **_k: topics.append(a))
    topic_capture.handle_pre_compact("quiet")
    assert topics == []
    assert [arg(cmd, "--") for cmd, _ in spawned] == [str(transcript)]
    assert list(rows(idx)) == [str(transcript)]


def test_hook_spawns_a_detached_copy(
    tmp_path: Path,
    session: Path,
    projects_root: Path,
    archive_dir: Path,
    hook_env: None,
    monkeypatch: pytest.MonkeyPatch,
    real_copier: None,
) -> None:
    class NotWaitedOn:
        def __getattr__(self, name: str) -> object:
            raise AssertionError(f"the hook used the Popen's {name}")

    calls: list[Spawn] = []
    handle = NotWaitedOn()

    def fake_popen(cmd: list[str], **kwargs: object) -> object:
        calls.append((cmd, kwargs))
        return handle

    monkeypatch.setattr(archive_spawn, "Popen", fake_popen)
    for name in ("PYTHONSAFEPATH", "PYTHONWARNINGS", "PYTHONDEVMODE"):
        monkeypatch.setenv(name, "1")
    assert archive_spawn.start_copy(session, transcript_only=False) is handle
    [(cmd, kwargs)] = calls
    assert cmd[:3] == [sys.executable, str(Path(archive_spawn.__file__).resolve()), "copy"]
    assert cmd[-2:] == ["--", str(session)]
    assert arg(cmd, "--db") == str(tmp_path / "s.db")
    assert arg(cmd, "--archive-dir") == str(archive_dir)
    assert arg(cmd, "--source-env") == str(projects_root)
    assert "--transcript-only" not in cmd
    assert {"PYTHONSAFEPATH", "PYTHONWARNINGS", "PYTHONDEVMODE"}.isdisjoint(kwargs["env"])  # type: ignore[arg-type]
    assert kwargs["start_new_session"] is True
    assert (kwargs["stdin"], kwargs["stdout"], kwargs["stderr"]) == (subprocess.DEVNULL,) * 3


def test_hook_returns_before_the_copy_finishes(
    idx: SessionIndexer,
    session: Path,
    archive_dir: Path,
    hook_env: None,
    started: list[subprocess.Popen[bytes]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(topic_capture, "write_topic_db", lambda *_a, **_k: None)  # it would wait on the lock too
    holder = sqlite3.connect(idx.db_path)
    holder.execute("BEGIN IMMEDIATE")  # the copier can't write its row, so it can't finish
    try:
        topic_capture.handle_pre_compact(SID)  # returned: the hook didn't wait
        [proc] = started
        deadline = time.monotonic() + 30
        while not list(archive_dir.rglob(".tmp-*")) and time.monotonic() < deadline:
            assert proc.poll() is None
            time.sleep(0.01)
        assert list(archive_dir.rglob(".tmp-*")), "the copier never started its copy"
        assert proc.poll() is None  # blocked on the DB lock, mid-copy
        assert not list(archive_dir.rglob("*.gz"))
    finally:
        holder.rollback()
        holder.close()
    assert proc.wait(timeout=60) == 0
    assert list(rows(idx)) == [str(session)]
    assert not (archive_dir / ".copy-errors.log").exists()


def test_hooks_spawned_copy_completes(
    idx: SessionIndexer,
    session: Path,
    archive_dir: Path,
    hook_env: None,
    no_reindex: list[str],
    started: list[subprocess.Popen[bytes]],
) -> None:
    topic_capture.handle_session_end(SID)
    [proc] = started
    assert proc.wait(timeout=60) == 0
    found = rows(idx)
    assert len(found) == 3
    for path, row in found.items():
        assert gzip.decompress((archive_dir / row.archive_path).read_bytes()) == Path(path).read_bytes()


def test_spawned_copy_runs_with_pythonsafepath_set(
    idx: SessionIndexer,
    session: Path,
    hook_env: None,
    monkeypatch: pytest.MonkeyPatch,
    started: list[subprocess.Popen[bytes]],
) -> None:
    monkeypatch.setenv("PYTHONSAFEPATH", "1")
    proc = archive_spawn.start_copy(session, transcript_only=True)
    assert proc is started[0]
    assert proc.wait(timeout=60) == 0
    assert os.environ["PYTHONSAFEPATH"] == "1"
    assert list(rows(idx)) == [str(session)]


def test_hook_exits_0_when_the_spawn_fails(
    idx: SessionIndexer,
    session: Path,
    hook_env: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    real_copier: None,
) -> None:
    monkeypatch.setattr(topic_capture, "_STDIN_DATA", {"session_id": SID})
    monkeypatch.setattr(sys, "argv", ["session-topic-capture", "PreCompact"])

    def no_fork(cmd: list[str], **kwargs: object) -> object:
        raise OSError("Resource temporarily unavailable")

    monkeypatch.setattr(archive_spawn, "Popen", no_fork)
    topic_capture.main()  # returns: exit status 0
    out, err = capsys.readouterr()
    assert out == ""
    assert len(err.splitlines()) == 1 and "Resource temporarily unavailable" in err

    monkeypatch.setattr(archive_spawn, "Popen", lambda cmd, **kwargs: object())
    topic_capture.main()
    assert capsys.readouterr() == ("", "")


def copier(transcript: Path, db: Path, archive_dir: Path, source_env: str) -> subprocess.CompletedProcess[bytes]:
    """Run the background copier in the foreground, as spawn_copy starts it."""
    return run_copier(Path(archive_spawn.__file__), transcript, db, archive_dir, source_env)


def run_copier(
    script: Path, transcript: Path, db: Path, archive_dir: Path, source_env: str
) -> subprocess.CompletedProcess[bytes]:
    cmd = [sys.executable, str(script), "copy", f"--db={db}", f"--archive-dir={archive_dir}"]
    cmd += [f"--source-env={source_env}", "--", str(transcript)]
    return subprocess.run(cmd, capture_output=True, check=False, timeout=60)


def test_copier_logs_failures(tmp_path: Path, session: Path, archive_dir: Path) -> None:
    archive_dir.mkdir()
    log = archive_dir / ".copy-errors.log"
    log.write_text("".join(f"2026-12-01T00:00:00 old {n}\n" for n in range(200)))
    missing = session.parent / "gone.jsonl"
    out = copier(missing, tmp_path / "none.db", archive_dir, str(session.parent.parent))
    assert (out.stdout, out.stderr) == (b"", b"")
    lines = log.read_text().splitlines()
    assert len(lines) == 200 and lines[0].endswith("old 1")
    assert str(missing) in lines[-1]

    garbage = tmp_path / "garbage.db"
    garbage.write_bytes(b"not a database" * 100)
    out = copier(session, garbage, archive_dir, str(session.parent.parent))
    assert (out.stdout, out.stderr) == (b"", b"")
    assert garbage.read_bytes() == b"not a database" * 100
    lines = log.read_text().splitlines()
    assert len(lines) == 200 and "garbage.db" in lines[-1] and "old 1" not in lines[0]
    copy = archive_dir / archive.env_folder(str(session.parent.parent)) / PROJECT / f"{SID}.jsonl.gz"
    assert gzip.decompress(copy.read_bytes()) == session.read_bytes()  # still copied, without a row


def test_hook_without_the_table_still_writes_the_copy(
    idx: SessionIndexer,
    session: Path,
    projects_root: Path,
    archive_dir: Path,
    hook_env: None,
    spawned: list[Spawn],
) -> None:
    assert idx.db.execute("PRAGMA journal_mode = DELETE").fetchone()[0] == "delete"  # so a switch would show
    idx.db.execute("DROP TABLE archive_files")
    idx.db.execute("PRAGMA user_version = 14")
    idx.db.commit()
    schema = idx.db.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall()
    header = idx.db_path.read_bytes()[:100]
    archive_spawn.start_copy(session, transcript_only=True)  # the copier alone: the hook's topic write is a write
    assert len(spawned) == 1
    copy = archive_dir / archive.env_folder(str(projects_root)) / PROJECT / f"{SID}.jsonl.gz"
    assert gzip.decompress(copy.read_bytes()) == session.read_bytes()
    assert idx.db.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall() == schema
    assert idx.db.execute("PRAGMA user_version").fetchone()[0] == 14
    assert idx.db_path.read_bytes()[:100] == header
    assert idx.db.execute("PRAGMA journal_mode").fetchone()[0] == "delete"

    nxt = SessionIndexer(db_path=idx.db_path, projects_dirs=[projects_root], archive_dir=archive_dir)
    nxt.connect()
    try:
        nxt.index_incremental()
        assert str(session) in rows(nxt)
    finally:
        nxt.close()


def test_copier_never_creates_a_db(
    tmp_path: Path, session: Path, projects_root: Path, archive_dir: Path, hook_env: None, spawned: list[Spawn]
) -> None:
    archive_spawn.start_copy(session, transcript_only=False)  # the copier alone: the hook's topic write opens the DB
    assert arg(spawned[0][0], "--db") == str(tmp_path / "s.db")
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("s.db")]
    copy = archive_dir / archive.env_folder(str(projects_root)) / PROJECT / f"{SID}.jsonl.gz"
    assert gzip.decompress(copy.read_bytes()) == session.read_bytes()


def test_hook_source_path_matches_the_pass(
    idx: SessionIndexer, session: Path, hook_env: None, spawned: list[Spawn], no_reindex: list[str]
) -> None:
    def keys(i: SessionIndexer) -> set[tuple[str, str, str, str, int]]:
        return {(r.source_path, r.source_env, r.archive_path, r.session_id, r.is_transcript) for r in rows(i).values()}

    topic_capture.handle_session_end(SID)
    from_hook = keys(idx)
    assert len(from_hook) == 3
    idx.db.execute("DELETE FROM archive_files")
    idx.db.commit()
    idx.index_incremental()
    assert keys(idx) == from_hook


def test_hook_is_silent_under_python_warnings(
    tmp_path: Path, idx: SessionIndexer, session: Path, projects_root: Path, archive_dir: Path
) -> None:
    """The hook drops its running copier's Popen; even with every warning an error, it prints nothing."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SESSION_INDEX_", "CLAUDE_"))}
    env |= {"PYTHONWARNINGS": "error", "PYTHONDEVMODE": "1", "PYTHONPATH": str(Path(__file__).parent.parent)}
    env |= {"HOME": str(tmp_path / "home"), "SESSION_INDEX_PROJECTS": str(projects_root)}
    env |= {"SESSION_INDEX_DB": str(idx.db_path), "SESSION_INDEX_ARCHIVE": str(archive_dir)}
    env["SESSION_INDEX_TOPICS"] = str(tmp_path / "topics")
    out = subprocess.run(
        [sys.executable, "-m", "session_index.topic_capture", "PreCompact"],
        input=json.dumps({"session_id": SID}).encode(),
        capture_output=True,
        env=env,
        cwd=tmp_path,
        check=False,
        timeout=60,
    )
    assert (out.returncode, out.stdout, out.stderr.decode()) == (0, b"", "")
    deadline = time.monotonic() + 30  # the copier outlives the hook; let it land before the tmp dir goes
    while str(session) not in rows(idx) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert str(session) in rows(idx)


def test_copier_logs_when_it_cannot_import(tmp_path: Path, session: Path, archive_dir: Path) -> None:
    lone = tmp_path / "lone"
    lone.mkdir()
    shutil.copy(archive_spawn.__file__, lone / "archive_spawn.py")  # no package beside it
    archive_dir.mkdir()
    out = run_copier(lone / "archive_spawn.py", session, tmp_path / "s.db", archive_dir, str(session.parent.parent))
    assert (out.returncode, out.stdout, out.stderr) == (0, b"", b"")
    [entry] = (archive_dir / ".copy-errors.log").read_text().splitlines()
    assert "archive_spawn.py" in entry and "ModuleNotFoundError" in entry
