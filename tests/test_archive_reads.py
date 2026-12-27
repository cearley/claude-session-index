"""Reads and rebuilds from the raw archive (A1 D5, D6): once a transcript is gone, `context`, `resume` and a due
re-parse read its archive copy; a row with neither a source nor a copy stays frozen.

Fixtures are test_archive.py's: a tmp projects dir, a tmp DB and a tmp archive_dir. `hook_env` and `session` come
before `idx` in a signature, so the indexer reads the same config (project names among it) as the CLI does."""

import gzip
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

from session_index import archive, cli, resume, transcripts
from session_index.indexer import PARSER_VERSION, SessionIndexer
from session_index.search import SessionSearch
from tests.conftest import copy_fixture
from tests.test_archive import PROJECT, SID, add_session, archive_dir, hook_env, idx, line, row_of, session

__all__ = ["archive_dir", "hook_env", "idx", "session"]  # fixtures shared with test_archive.py

UNCOMPARED = ("indexed_at", "last_modified")  # set by the clock, not the parse (design D6)


def run_cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str) -> str:
    return run_cli_err(monkeypatch, capsys, db, *args)[0]


def run_cli_err(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str
) -> tuple[str, str]:
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), *args])
    cli.main()
    captured = capsys.readouterr()
    return captured.out, captured.err


def reads(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> dict[str, str]:
    """What the transcript-reading commands print, plus search, which reads only the DB."""
    return {
        "search": run_cli(monkeypatch, capsys, db, "search", "config.py", "--context"),
        "context": run_cli(monkeypatch, capsys, db, "context", SID),
        "resume": run_cli(monkeypatch, capsys, db, "resume"),
    }


def session_rows(conn: sqlite3.Connection, sid: str) -> dict[str, list[tuple[object, ...]]]:
    """Every table's rows for one session (the tables with a session_id column), less the clock columns."""
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE 'session_content_%' AND name != 'archive_files' ORDER BY name"
        )
    ]
    out: dict[str, list[tuple[object, ...]]] = {}
    for table in tables:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        if "session_id" not in cols:
            continue
        keep = ", ".join(c for c in cols if c not in UNCOMPARED)
        found = conn.execute(f"SELECT {keep} FROM {table} WHERE session_id = ?", (sid,))
        out[table] = sorted((tuple(r) for r in found), key=repr)
    project = "SELECT p.project_id, p.name FROM projects p JOIN sessions s USING (project_id) WHERE s.session_id = ?"
    out["projects"] = [tuple(r) for r in conn.execute(project, (sid,))]
    return out


def spoil(conn: sqlite3.Connection, sid: str) -> None:
    """Make every table's rows for sid differ from a parse, so only a re-parse can restore them."""
    for table in session_rows(conn, sid):
        if table not in ("sessions", "projects"):
            conn.execute(f"DELETE FROM {table} WHERE session_id = ?", (sid,))
    conn.execute("UPDATE sessions SET title = 'stale', exchange_count = -1 WHERE session_id = ?", (sid,))
    conn.commit()


def move_away(path: Path, tmp_path: Path) -> Path:
    gone = tmp_path / "moved-away"
    gone.mkdir(exist_ok=True)
    return Path(shutil.move(path, gone / path.name))


def test_reads_fall_back_to_the_archive(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    before = reads(monkeypatch, capsys, idx.db_path)
    assert "Please read config.py" in before["context"] and "🧑" in before["resume"]
    move_away(session, tmp_path)
    assert reads(monkeypatch, capsys, idx.db_path) == before


def test_resume_card_reads_the_archive_copy(hook_env: None, session: Path, idx: SessionIndexer, tmp_path: Path) -> None:
    idx.index_incremental()
    searcher = SessionSearch(db_path=idx.db_path)
    searcher.connect()
    try:
        (found,) = searcher.find()
        before = resume.format_resume_entry(found, searcher)
        move_away(session, tmp_path)
        assert resume.format_resume_entry(found, searcher) == before
    finally:
        searcher.close()
    assert "🧑 Please read config.py" in before


def test_reads_ignore_bytes_past_the_valid_length(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    original = session.read_bytes()
    before = reads(monkeypatch, capsys, idx.db_path)
    row = row_of(idx, session)
    with (archive_dir / row.archive_path).open("ab") as f:  # an append that wrote a whole member but never committed
        f.write(gzip.compress(line("UNCOMMITTED-APPEND")))
    move_away(session, tmp_path)
    after = reads(monkeypatch, capsys, idx.db_path)
    assert after == before
    assert "UNCOMMITTED-APPEND" not in "".join(after.values())

    with transcripts.readable(idx.db_path, session) as path:
        assert path is not None and path.read_bytes() == original


def test_reads_work_on_a_db_without_the_archive_table(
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
    db = idx.db_path

    def outputs() -> dict[str, str]:
        return {
            "find": run_cli(monkeypatch, capsys, db, "find"),
            "recent": run_cli(monkeypatch, capsys, db, "recent"),
            **reads(monkeypatch, capsys, db),
        }

    before = outputs()
    move_away(session, tmp_path)
    after = outputs()
    assert (after["find"], after["recent"]) == (before["find"], before["recent"])
    assert "🧑" in before["resume"] and "🧑" not in after["resume"]  # no copy: the card has no prompts
    assert "Please read config.py" in before["context"] and "All exchanges (0 shown)" in after["context"]
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'archive_files'").fetchone() is None
    finally:
        conn.close()


@pytest.mark.parametrize("pass_args", [("index", "--force"), ("index", "--backfill", "--force")])
def test_forced_reindex_rebuilds_from_the_archive(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    pass_args: tuple[str, ...],
) -> None:
    idx.index_incremental()
    parsed = session_rows(idx.db, SID)  # a parse of the original transcript
    assert parsed["sessions"] and parsed["session_tools"]
    move_away(session, tmp_path)
    spoil(idx.db, SID)
    out = run_cli(monkeypatch, capsys, idx.db_path, *pass_args)
    assert "1 indexed" in out or "1 new/updated" in out
    rebuilt = session_rows(idx.db, SID)
    for table, expected in parsed.items():
        assert rebuilt[table] == expected, table


def test_forced_reindex_keeps_a_moved_sessions_path(
    hook_env: None, session: Path, idx: SessionIndexer, projects_root: Path
) -> None:
    idx.index_incremental()
    new_dir = projects_root / "-Users-testuser-work-moved-project"
    new_dir.mkdir()
    moved = Path(shutil.move(session, new_dir / session.name))
    with moved.open("ab") as f:
        f.write(line("only in the moved file"))
    idx.index_incremental(force=True)
    row = idx.db.execute("SELECT file_path, project FROM sessions WHERE session_id = ?", (SID,)).fetchone()
    assert tuple(row) == (str(moved), new_dir.name)
    content = idx.db.execute(
        "SELECT group_concat(content) FROM session_content WHERE session_id = ?", (SID,)
    ).fetchone()[0]
    assert "only in the moved file" in content


def test_rebuild_uses_the_rows_own_copy(tmp_path: Path, archive_dir: Path) -> None:
    roots = {name: tmp_path / name / ".claude" / "projects" for name in ("a", "b")}
    paths: dict[str, Path] = {}
    for name, root in roots.items():
        (root / PROJECT).mkdir(parents=True)
        paths[name] = add_session(root / PROJECT)
        with paths[name].open("ab") as f:
            f.write(line(f"only in env {name}"))
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[roots["b"], roots["a"]], archive_dir=archive_dir)
    i.connect()
    try:
        i.index_incremental()  # a is walked last, so the row is a's
        assert i.db.execute("SELECT file_path FROM sessions").fetchone()[0] == str(paths["a"])
        for name, path in paths.items():
            move_away(path, tmp_path / name)
        spoil(i.db, SID)
        assert i.index_incremental(force=True)["indexed"] == 1
        row = i.db.execute("SELECT file_path, source_env FROM sessions WHERE session_id = ?", (SID,)).fetchone()
        assert tuple(row) == (str(paths["a"]), str(roots["a"]))
        content = i.db.execute("SELECT group_concat(content) FROM session_content").fetchone()[0]
        assert "only in env a" in content and "only in env b" not in content
    finally:
        i.close()


def test_parser_stale_archived_row_is_rebuilt(session: Path, idx: SessionIndexer, tmp_path: Path) -> None:
    idx.index_incremental()
    parsed = session_rows(idx.db, SID)
    move_away(session, tmp_path)
    spoil(idx.db, SID)
    idx.db.execute("UPDATE sessions SET parser_version = ?", (PARSER_VERSION - 1,))
    idx.db.commit()
    assert idx.index_incremental() == {"checked": 0, "indexed": 1, "unchanged": 0, "errors": 0}
    assert session_rows(idx.db, SID) == parsed
    assert idx.index_incremental()["indexed"] == 0  # not due again: current parser, not forced
    assert archive.rebuild_candidates(idx.db, set(), False) == []


def test_index_session_rebuilds_an_archived_session(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    parsed = session_rows(idx.db, SID)
    move_away(session, tmp_path)
    spoil(idx.db, SID)
    assert run_cli(monkeypatch, capsys, idx.db_path, "index", "--session", "basic-se") == "Indexed: basic-se\n"
    assert session_rows(idx.db, SID) == parsed


def test_index_session_finds_a_hook_archived_session(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    projects_root: Path,
    tmp_path: Path,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert archive.sweep_session(idx.db, session, str(projects_root), archive_dir) == []  # as a hook's copier does
    assert idx.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    move_away(session, tmp_path)
    assert run_cli(monkeypatch, capsys, idx.db_path, "index", "--session", SID).endswith(f"Indexed: {SID}\n")
    row = idx.db.execute("SELECT file_path, source_env, project FROM sessions WHERE session_id = ?", (SID,)).fetchone()
    assert tuple(row) == (str(session), str(projects_root), PROJECT)


def test_index_session_archived_prefix_is_ambiguous(
    hook_env: None,
    idx: SessionIndexer,
    project_dir: Path,
    projects_root: Path,
    tmp_path: Path,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = copy_fixture(SID, project_dir)
    second = project_dir / "basic-sequel.jsonl"
    shutil.copy(first, second)
    for path in (first, second):
        archive.sweep_session(idx.db, path, str(projects_root), archive_dir)
        move_away(path, tmp_path)
    capsys.readouterr()
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, capsys, idx.db_path, "index", "--session", "basic-se")
    assert exc.value.code == 1
    assert (
        capsys.readouterr().err == "Ambiguous session ID 'basic-se' matches 2 sessions: basic-sequel, basic-session\n"
    )
    assert idx.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_unarchived_row_without_source_stays_frozen(
    session: Path, idx: SessionIndexer, tmp_path: Path, archive_dir: Path
) -> None:
    idx.index_incremental()
    shutil.rmtree(archive_dir)
    idx.db.execute("DELETE FROM archive_files")
    idx.db.execute("UPDATE sessions SET parser_version = ?", (PARSER_VERSION - 1,))
    idx.db.commit()
    move_away(session, tmp_path)
    frozen = idx.db.execute("SELECT * FROM sessions").fetchall()
    assert idx.index_incremental(force=True) == {"checked": 0, "indexed": 0, "unchanged": 0, "errors": 0}
    assert idx.backfill_all(force=True) == {"total": 0, "indexed": 0, "skipped": 0, "errors": 0}
    assert idx.db.execute("SELECT * FROM sessions").fetchall() == frozen
    assert not idx.index_session(session_id=SID)


def test_rebuild_skips_a_session_the_walk_visited(
    session: Path, idx: SessionIndexer, projects_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The walk found the session at a new path but couldn't parse it: its row keeps the old, gone, archived path,
    and is not rebuilt from that stale copy."""
    idx.index_incremental()
    new_dir = projects_root / "-Users-testuser-work-moved-project"
    new_dir.mkdir()
    moved = Path(shutil.move(session, new_dir / session.name))
    spoil(idx.db, SID)
    parse = idx._parse_session  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(idx, "_parse_session", lambda path, **kw: None if path == moved else parse(path, **kw))
    assert idx.index_incremental(force=True) == {"checked": 1, "indexed": 0, "unchanged": 0, "errors": 1}
    row = idx.db.execute("SELECT file_path, title FROM sessions WHERE session_id = ?", (SID,)).fetchone()
    assert tuple(row) == (str(session), "stale")


def test_rebuild_skips_a_row_whose_source_exists(tmp_path: Path, idx: SessionIndexer, archive_dir: Path) -> None:
    """A row whose transcript exists outside the walked projects dirs is never rebuilt from its copy."""
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / PROJECT).mkdir(parents=True)
    path = copy_fixture(SID, elsewhere / PROJECT)
    assert archive.sweep_session(idx.db, path, str(elsewhere), archive_dir) == []
    assert idx.index_session(file_path=str(path))
    spoil(idx.db, SID)
    assert idx.index_incremental(force=True) == {"checked": 0, "indexed": 0, "unchanged": 0, "errors": 0}
    assert idx.db.execute("SELECT title FROM sessions").fetchone()[0] == "stale"


def test_rebuild_fills_a_missing_source_env(
    session: Path, idx: SessionIndexer, projects_root: Path, tmp_path: Path
) -> None:
    idx.index_incremental()
    move_away(session, tmp_path)
    idx.db.execute("UPDATE sessions SET source_env = NULL")
    idx.db.commit()
    assert idx.index_incremental(force=True)["indexed"] == 1
    assert idx.db.execute("SELECT source_env FROM sessions").fetchone()[0] == str(projects_root)


def test_unreadable_copy_is_reported_on_reads_only(
    hook_env: None,
    session: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    archive_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    idx.index_incremental()
    row = row_of(idx, session)
    move_away(session, tmp_path)
    (archive_dir / row.archive_path).unlink()
    said = f"sessions: archive copy unreadable: {row.archive_path} (No such file or directory)\n"
    for args in (("context", SID), ("resume",)):
        assert run_cli_err(monkeypatch, capsys, idx.db_path, *args)[1] == said
    out, err = run_cli_err(monkeypatch, capsys, idx.db_path, "index", "--force")
    assert (out, err) == ("Incremental: 0 new/updated, 0 unchanged, 1 errors\n", "")


def test_index_session_indexed_prefix_without_copies_is_not_found(
    hook_env: None,
    project_dir: Path,
    idx: SessionIndexer,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    first = copy_fixture(SID, project_dir)
    second = Path(shutil.copy(first, project_dir / "basic-sequel.jsonl"))
    for path in (first, second):
        assert idx.index_session(file_path=str(path))  # indexed, never archived
        move_away(path, tmp_path)
    with pytest.raises(SystemExit) as exc:
        run_cli(monkeypatch, capsys, idx.db_path, "index", "--session", "basic-se")
    assert exc.value.code == 1
    assert capsys.readouterr().err == "Session file not found: basic-se\nFailed to index: basic-se\n"


def two_envs(tmp_path: Path, archive_dir: Path) -> tuple[dict[str, Path], dict[str, Path]]:
    """The same session archived (not indexed) in env folders a and b, then moved away: (roots, paths)."""
    roots = {name: tmp_path / name / ".claude" / "projects" for name in ("a", "b")}
    paths: dict[str, Path] = {}
    for name, root in roots.items():
        (root / PROJECT).mkdir(parents=True)
        paths[name] = copy_fixture(SID, root / PROJECT)
        assert archive.sweep_session(None, paths[name], str(root), archive_dir) == []
    return roots, paths


def test_index_session_never_uses_another_envs_copy(
    tmp_path: Path, archive_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    roots, paths = two_envs(tmp_path, archive_dir)
    i = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[roots["a"], roots["b"]], archive_dir=archive_dir)
    i.connect()
    try:
        assert archive.sweep_session(i.db, paths["b"], str(roots["b"]), archive_dir) == []  # b's copy has a row
        assert i.index_session(file_path=str(paths["a"]))  # a's is indexed, its copy has none
        for name, path in paths.items():
            move_away(path, tmp_path / name)
        capsys.readouterr()
        assert not i.index_session(session_id=SID)
        assert capsys.readouterr().err == f"Session file not found: {SID}\n"
        assert i.db.execute("SELECT file_path FROM sessions").fetchone()[0] == str(paths["a"])
    finally:
        i.close()


@pytest.mark.parametrize(("order", "expected"), [("ab", "a"), ("ba", "b"), ("", "a")])
def test_index_session_picks_a_copy_by_projects_dir_order(
    tmp_path: Path, archive_dir: Path, order: str, expected: str
) -> None:
    """Exact-id copies in several environments, none indexed: the configured projects dirs' order decides, else
    the first source path."""
    roots, paths = two_envs(tmp_path, archive_dir)
    i = SessionIndexer(
        db_path=tmp_path / "s.db", projects_dirs=[roots[name] for name in order], archive_dir=archive_dir
    )
    i.connect()
    try:
        for name, path in paths.items():
            assert archive.sweep_session(i.db, path, str(roots[name]), archive_dir) == []
            move_away(path, tmp_path / name)
        assert i.index_session(session_id=SID)
        assert i.db.execute("SELECT file_path FROM sessions").fetchone()[0] == str(paths[expected])
    finally:
        i.close()
