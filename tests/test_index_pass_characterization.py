"""Characterization of the two index passes (A1 task 0.1): `backfill_all` and `index_incremental`.

Pins their stats keys and totals for new, unchanged, modified, moved, parser-stale, forced and failed
files, the progress and summary lines, the `source_env` patch on skipped rows, and `_prune_projects`
running once per pass, so the D6 refactor can be checked against them.
"""

import os
import shutil
import sqlite3
from pathlib import Path

import pytest

from session_index import indexer as indexer_module
from session_index.indexer import SessionIndexer
from tests.conftest import copy_fixture

FIXTURES = ("basic-session", "compaction-session", "events-session")


def _populate(project_dir: Path) -> list[Path]:
    return [copy_fixture(name, project_dir) for name in FIXTURES]


def _backfill_stats(indexed: int = 0, skipped: int = 0, errors: int = 0) -> dict[str, int]:
    return {"total": indexed + skipped + errors, "indexed": indexed, "skipped": skipped, "errors": errors}


def _incremental_stats(indexed: int = 0, unchanged: int = 0, errors: int = 0) -> dict[str, int]:
    return {"checked": indexed + unchanged + errors, "indexed": indexed, "unchanged": unchanged, "errors": errors}


def _summary(indexed: int, unchanged: int, errors: int) -> str:
    return f"\nBackfill complete: {indexed} indexed, {unchanged} unchanged, {errors} errors\n"


def _row(indexer: SessionIndexer, session_id: str):
    return indexer.db.execute(
        "SELECT file_path, source_env, parser_version, file_hash FROM sessions WHERE session_id=?", (session_id,)
    ).fetchone()


PASSES = ("backfill", "incremental")


def _run(indexer: SessionIndexer, which: str, force: bool = False) -> dict[str, int]:
    if which == "backfill":
        return dict(indexer.backfill_all(force=force))
    return dict(indexer.index_incremental(force=force))


def _expected(which: str, indexed: int = 0, unchanged: int = 0, errors: int = 0) -> dict[str, int]:
    if which == "backfill":
        return _backfill_stats(indexed, unchanged, errors)
    return _incremental_stats(indexed, unchanged, errors)


# -- stats keys and totals ----------------------------------------------------------------------------


@pytest.mark.parametrize("which", PASSES)
def test_new_files_are_all_indexed(indexer, project_dir, which):
    _populate(project_dir)
    assert _run(indexer, which) == _expected(which, indexed=3)


@pytest.mark.parametrize("which", PASSES)
def test_unchanged_files_are_counted_unchanged(indexer, project_dir, which):
    _populate(project_dir)
    _run(indexer, which)
    assert _run(indexer, which) == _expected(which, unchanged=3)


@pytest.mark.parametrize("which", PASSES)
def test_modified_file_is_reindexed(indexer, project_dir, which):
    paths = _populate(project_dir)
    _run(indexer, which)
    with paths[0].open("a") as f:
        f.write("\n")
    assert _run(indexer, which) == _expected(which, indexed=1, unchanged=2)


@pytest.mark.parametrize("which", PASSES)
def test_moved_file_is_reindexed_at_its_new_path(indexer, project_dir, projects_root, which):
    paths = _populate(project_dir)
    _run(indexer, which)
    other = projects_root / "-Users-testuser-work-other"
    other.mkdir()
    moved = other / paths[0].name
    shutil.move(str(paths[0]), str(moved))
    assert _run(indexer, which) == _expected(which, indexed=1, unchanged=2)
    assert _row(indexer, moved.stem)["file_path"] == str(moved)


@pytest.mark.parametrize("which", PASSES)
def test_parser_stale_row_is_reindexed(indexer, project_dir, which):
    paths = _populate(project_dir)
    _run(indexer, which)
    indexer.db.execute("UPDATE sessions SET parser_version=0 WHERE session_id=?", (paths[1].stem,))
    indexer.db.commit()
    assert _run(indexer, which) == _expected(which, indexed=1, unchanged=2)
    assert _row(indexer, paths[1].stem)["parser_version"] == indexer_module.PARSER_VERSION


@pytest.mark.parametrize("which", PASSES)
def test_forced_pass_reindexes_everything(indexer, project_dir, which):
    _populate(project_dir)
    _run(indexer, which)
    assert _run(indexer, which, force=True) == _expected(which, indexed=3)


@pytest.mark.parametrize("which", PASSES)
def test_unparseable_file_counts_as_an_error(indexer, project_dir, monkeypatch, which):
    paths = _populate(project_dir)
    real_parse = indexer._parse_session

    def parse(session_path: Path, source_env: str | None = None):
        return None if session_path == paths[0] else real_parse(session_path, source_env=source_env)

    monkeypatch.setattr(indexer, "_parse_session", parse)
    assert _run(indexer, which) == _expected(which, indexed=2, errors=1)


@pytest.mark.parametrize("which", PASSES)
def test_failed_upsert_counts_as_an_error(indexer, project_dir, monkeypatch, which):
    _populate(project_dir)
    monkeypatch.setattr(indexer, "_upsert_session", lambda data, children=None: False)
    assert _run(indexer, which) == _expected(which, errors=3)


@pytest.mark.parametrize("which", PASSES)
def test_walk_covers_every_dir_and_only_jsonl_files(tmp_path, which):
    first = tmp_path / "a" / "projects"
    second = tmp_path / "b" / "projects"
    for root, name in ((first, "basic-session"), (second, "compaction-session")):
        project = root / "-Users-testuser-work-demo"
        project.mkdir(parents=True)
        copy_fixture(name, project)
        (project / "notes.txt").write_text("not a transcript")
        (root / "stray.jsonl").write_text("{}\n")  # not inside a project folder
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[first, tmp_path / "missing", second])
    idx.connect()
    try:
        assert _run(idx, which) == _expected(which, indexed=2)
        assert _row(idx, "basic-session")["source_env"] == str(first)
        assert _row(idx, "compaction-session")["source_env"] == str(second)
    finally:
        idx.close()


# -- printed lines ------------------------------------------------------------------------------------


def test_backfill_prints_found_progress_and_summary_lines(indexer, project_dir, capsys):
    _populate(project_dir)
    indexer.backfill_all(progress_interval=2)
    assert capsys.readouterr().out == (
        "Found 3 session files to index\n  Progress: 2/3 (1 indexed, 0 errors)\n" + _summary(3, 0, 0)
    )


def test_backfill_progress_line_counts_errors(indexer, project_dir, monkeypatch, capsys):
    _populate(project_dir)
    monkeypatch.setattr(indexer, "_upsert_session", lambda data, children=None: False)
    indexer.backfill_all(progress_interval=1)
    assert capsys.readouterr().out == (
        "Found 3 session files to index\n"
        "  Progress: 1/3 (0 indexed, 0 errors)\n"
        "  Progress: 2/3 (0 indexed, 1 errors)\n"
        "  Progress: 3/3 (0 indexed, 2 errors)\n" + _summary(0, 0, 3)
    )


def test_backfill_summary_on_an_unchanged_pass(indexer, project_dir, capsys):
    _populate(project_dir)
    indexer.backfill_all()
    capsys.readouterr()
    indexer.backfill_all()
    assert capsys.readouterr().out == "Found 3 session files to index\n" + _summary(0, 3, 0)


def test_backfill_with_no_files(indexer, capsys):
    assert _run(indexer, "backfill") == _backfill_stats()
    assert capsys.readouterr().out == "Found 0 session files to index\n" + _summary(0, 0, 0)


def test_incremental_prints_nothing(indexer, project_dir, capsys):
    _populate(project_dir)
    indexer.index_incremental()
    indexer.index_incremental()
    assert capsys.readouterr().out == ""


# -- source_env patch on skipped rows -----------------------------------------------------------------


def test_backfill_patches_null_source_env_on_a_skipped_row(indexer, project_dir, projects_root):
    paths = _populate(project_dir)
    indexer.backfill_all()
    indexer.db.execute("UPDATE sessions SET source_env=NULL WHERE session_id=?", (paths[0].stem,))
    indexer.db.commit()
    assert _run(indexer, "backfill") == _backfill_stats(skipped=3)
    # Read through a second connection: the patch is committed, not just pending on the indexer's.
    with sqlite3.connect(indexer.db_path) as other:
        row = other.execute("SELECT source_env FROM sessions WHERE session_id=?", (paths[0].stem,)).fetchone()
    assert row == (str(projects_root),)


def test_backfill_leaves_a_set_source_env_on_a_skipped_row(indexer, project_dir):
    paths = _populate(project_dir)
    indexer.backfill_all()
    indexer.db.execute("UPDATE sessions SET source_env='/elsewhere' WHERE session_id=?", (paths[0].stem,))
    indexer.db.commit()
    assert _run(indexer, "backfill") == _backfill_stats(skipped=3)
    assert _row(indexer, paths[0].stem)["source_env"] == "/elsewhere"


def test_incremental_does_not_patch_null_source_env(indexer, project_dir):
    paths = _populate(project_dir)
    indexer.index_incremental()
    indexer.db.execute("UPDATE sessions SET source_env=NULL WHERE session_id=?", (paths[0].stem,))
    indexer.db.commit()
    assert indexer.index_incremental() == _incremental_stats(unchanged=3)
    assert _row(indexer, paths[0].stem)["source_env"] is None


# -- _prune_projects once per pass --------------------------------------------------------------------


@pytest.mark.parametrize("which", PASSES)
@pytest.mark.parametrize("files", [0, 3])
def test_prune_projects_runs_once_per_pass(indexer, project_dir, monkeypatch, which, files):
    if files:
        _populate(project_dir)
    calls: list[object] = []
    monkeypatch.setattr(indexer_module, "_prune_projects", calls.append)
    _run(indexer, which)
    assert calls == [indexer.db]


# -- one session id under two projects dirs ------------------------------------------------------------


@pytest.fixture
def two_envs(tmp_path):
    """The same transcript stem under two projects dirs, walked first then second."""
    roots = [tmp_path / "first" / "projects", tmp_path / "second" / "projects"]
    paths = []
    for root in roots:
        project = root / "-Users-testuser-work-demo"
        project.mkdir(parents=True)
        paths.append(copy_fixture("basic-session", project))
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=roots)
    idx.connect()
    yield idx, roots, paths
    idx.close()


def _set_mtimes(paths: list[Path], *mtimes: int) -> None:
    for path, mtime in zip(paths, mtimes, strict=True):
        os.utime(path, (mtime, mtime))


def _collision_warning(roots: list[Path], paths: list[Path], previous: int, now: int) -> str:
    return (
        f"WARNING: session_id basic-session was previously indexed from {roots[previous]} "
        f"(file: {paths[previous]}) and is now also seen under {roots[now]}. session_id is assumed unique "
        "across environments; this session_id is not. The newer file will overwrite the older row.\n"
    )


@pytest.mark.parametrize("which", PASSES)
def test_same_id_with_same_hash_keeps_the_first_dirs_row(two_envs, capsys, which):
    """Equal size and mtime: the second file looks unchanged (its recorded path exists), so it never
    overwrites, and no warning is printed."""
    idx, roots, paths = two_envs
    _set_mtimes(paths, 1_700_000_000, 1_700_000_000)
    assert _run(idx, which) == _expected(which, indexed=1, unchanged=1)
    assert _run(idx, which) == _expected(which, unchanged=2)
    assert tuple(_row(idx, "basic-session"))[:2] == (str(paths[0]), str(roots[0]))
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("which", PASSES)
def test_same_id_with_different_hashes_flips_every_pass_with_a_warning(two_envs, capsys, which):
    """Different mtimes: each file's hash differs from the row the other wrote, so both re-parse on
    every pass, the last one walked wins, and each overwrite across environments warns."""
    idx, roots, paths = two_envs
    _set_mtimes(paths, 1_700_000_000, 1_700_000_100)
    assert _run(idx, which) == _expected(which, indexed=2)
    assert tuple(_row(idx, "basic-session"))[:2] == (str(paths[1]), str(roots[1]))
    assert capsys.readouterr().err == _collision_warning(roots, paths, 0, 1)

    assert _run(idx, which) == _expected(which, indexed=2)
    assert tuple(_row(idx, "basic-session"))[:2] == (str(paths[1]), str(roots[1]))
    assert capsys.readouterr().err == _collision_warning(roots, paths, 1, 0) + _collision_warning(roots, paths, 0, 1)


def test_same_id_backfill_patches_null_source_env_from_the_first_dir_only(two_envs, capsys):
    idx, roots, paths = two_envs
    _set_mtimes(paths, 1_700_000_000, 1_700_000_000)
    idx.backfill_all()
    idx.db.execute("UPDATE sessions SET source_env=NULL")
    idx.db.commit()
    assert _run(idx, "backfill") == _backfill_stats(skipped=2)
    with sqlite3.connect(idx.db_path) as other:
        row = other.execute("SELECT file_path, source_env FROM sessions").fetchall()
    assert row == [(str(paths[0]), str(roots[0]))]
    assert capsys.readouterr().err == ""


def test_same_id_with_different_hashes_and_null_source_env_warns_only_once(two_envs, capsys):
    """A NULL source_env silences the first overwrite's warning; the second still warns."""
    idx, roots, paths = two_envs
    _set_mtimes(paths, 1_700_000_000, 1_700_000_100)
    idx.backfill_all()
    idx.db.execute("UPDATE sessions SET source_env=NULL")
    idx.db.commit()
    capsys.readouterr()
    assert _run(idx, "backfill") == _backfill_stats(indexed=2)
    assert tuple(_row(idx, "basic-session"))[:2] == (str(paths[1]), str(roots[1]))
    assert capsys.readouterr().err == _collision_warning(roots, paths, 0, 1)
