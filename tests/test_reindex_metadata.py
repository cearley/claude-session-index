"""Re-index metadata fixes (OpenSpec change fix-reindex-metadata): a re-parse
rewrites every session column, moved transcripts are re-parsed, the first-run
backfill honors the resolved projects directories, the /tmp scratch check is
a path check, and the resume card's compaction summary is the last one."""

import json
import os
import shutil
import sys

from session_index import cli, config
from session_index.indexer import SessionIndexer
from session_index.search import SessionSearch
from tests.conftest import copy_fixture
from tests.test_session_events import write_session


def _row(indexer, session_id):
    return indexer.conn.execute("SELECT * FROM sessions WHERE session_id=?", (session_id,)).fetchone()


# -- a re-parse rewrites every column ------------------------------------------


def test_reparse_updates_project_name(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))
    indexer.project_name_map = {project_dir.name: "Demo Renamed"}

    indexer.index_session(file_path=str(path))

    assert _row(indexer, "basic-session")["project_name"] == "Demo Renamed"


def test_reparse_updates_start_time(indexer, project_dir):
    path = write_session(project_dir, "timed", ["Read"])
    indexer.index_session(file_path=str(path))
    assert _row(indexer, "timed")["start_time"] == "2026-07-02T09:00:00.000Z"

    earlier = {"type": "user", "timestamp": "2026-07-01T08:00:00.000Z", "message": {"content": "An earlier prompt"}}
    path.write_text(json.dumps(earlier) + "\n" + path.read_text())
    indexer.index_session(file_path=str(path))

    assert _row(indexer, "timed")["start_time"] == "2026-07-01T08:00:00.000Z"


def test_collision_overwrite_updates_file_path(tmp_path, capsys):
    env_a = tmp_path / "a" / "projects"
    env_b = tmp_path / "b" / "projects"
    paths = []
    for env in (env_a, env_b):
        (env / "proj").mkdir(parents=True)
        paths.append(copy_fixture("basic-session", env / "proj"))
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[env_a, env_b])
    idx.connect()
    try:
        idx.index_session(file_path=str(paths[0]))
        idx.index_session(file_path=str(paths[1]))
        assert "WARNING" in capsys.readouterr().err
        assert _row(idx, "basic-session")["file_path"] == str(paths[1])
    finally:
        idx.close()


# -- moved and changed transcripts ---------------------------------------------


def _move_to_other_project(path, projects_root):
    other = projects_root / "-Users-testuser-work-other-project"
    other.mkdir()
    dst = other / path.name
    shutil.move(str(path), str(dst))  # a rename keeps size and mtime, so the hash is unchanged
    return dst


def test_incremental_reparses_a_moved_transcript(indexer, project_dir, projects_root):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_incremental()
    moved = _move_to_other_project(path, projects_root)

    stats = indexer.index_incremental()

    assert stats["indexed"] == 1
    row = _row(indexer, "basic-session")
    assert row["file_path"] == str(moved)
    assert row["project"] == "-Users-testuser-work-other-project"


def test_backfill_reparses_a_moved_transcript(indexer, project_dir, projects_root):
    path = copy_fixture("basic-session", project_dir)
    indexer.backfill_all()
    moved = _move_to_other_project(path, projects_root)

    stats = indexer.backfill_all()

    assert stats["indexed"] == 1
    assert _row(indexer, "basic-session")["file_path"] == str(moved)


def test_incremental_reparses_a_transcript_that_grew(indexer, project_dir):
    path = write_session(project_dir, "growing", ["Read"])
    indexer.index_incremental()
    before = _row(indexer, "growing")["message_count"]

    extra = {"type": "user", "timestamp": "2026-07-02T10:00:00.000Z", "message": {"content": "A third real prompt"}}
    with path.open("a") as f:
        f.write(json.dumps(extra) + "\n")
    stat = path.stat()
    os.utime(path, (stat.st_atime, stat.st_mtime + 10))

    stats = indexer.index_incremental()

    assert stats["indexed"] == 1
    assert _row(indexer, "growing")["message_count"] == before + 1


# -- first-run backfill --------------------------------------------------------


def _session_count(db_path):
    s = SessionSearch(db_path=db_path)
    s.connect()
    try:
        return s.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
    finally:
        s.close()


def test_ensure_indexed_backfills_the_given_dirs(tmp_path, project_dir, projects_root, capsys):
    copy_fixture("basic-session", project_dir)
    db_path = tmp_path / "fresh.db"

    assert config.ensure_indexed(db_path, projects_dirs=[projects_root]) is True

    assert "First run" in capsys.readouterr().out
    assert _session_count(db_path) == 1


def test_ensure_indexed_leaves_a_populated_db_alone(indexer, project_dir, projects_root):
    indexer.index_session(file_path=str(copy_fixture("basic-session", project_dir)))
    copy_fixture("compaction-session", project_dir)

    assert config.ensure_indexed(indexer.db_path, projects_dirs=[projects_root]) is False
    assert _session_count(indexer.db_path) == 1


def test_first_run_backfill_honors_projects_dir(tmp_path, project_dir, projects_root, monkeypatch, capsys):
    """The defaults point at an empty directory, so only --projects-dir can
    supply the session `recent` is expected to list."""
    empty = tmp_path / "default-projects"
    empty.mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(empty))
    copy_fixture("basic-session", project_dir)
    db_path = tmp_path / "fresh.db"
    monkeypatch.setattr(
        sys, "argv", ["sessions", "--db-path", str(db_path), "--projects-dir", str(projects_root), "recent"]
    )

    cli.main()

    assert "basic-se" in capsys.readouterr().out


# -- /tmp scratch check --------------------------------------------------------


def _scratch(cwd):
    """Automated status from cwd alone: several real turns and a touched file
    rule out the near-empty test."""
    return SessionIndexer._is_automated_session({"cwd": cwd}, 5, [{"path": "/x"}], [])


def test_tmp_lookalike_cwd_is_not_scratch():
    assert _scratch("/tmpfoo/project") is False
    assert _scratch("/private/tmpfoo") is False


def test_tmp_root_and_private_tmp_are_scratch():
    assert _scratch("/tmp") is True
    assert _scratch("/tmp/plugin-test") is True
    assert _scratch("/private/tmp") is True
    assert _scratch("/private/tmp/x/y") is True


# -- last compaction summary ---------------------------------------------------


def test_latest_compaction_summary_is_the_last_in_the_transcript(indexer, project_dir):
    entries = [
        {"type": "user", "timestamp": "2026-07-02T09:00:00.000Z", "message": {"content": "First real prompt here"}},
        {"type": "summary", "summary": "Alpha summary from the first compaction"},
        {"type": "user", "timestamp": "2026-07-02T10:00:00.000Z", "message": {"content": "Second real prompt here"}},
        {"type": "summary", "summary": "Omega summary from the second compaction"},
        {"type": "user", "timestamp": "2026-07-02T11:00:00.000Z", "message": {"content": "Third real prompt here"}},
    ]
    path = project_dir / "twice-compacted.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    indexer.index_session(file_path=str(path))

    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    assert searcher.latest_compaction_summary("twice-compacted") == "Omega summary from the second compaction"


def test_same_file_reachable_twice_settles(tmp_path):
    """Two configured dirs reaching one transcript (here via a symlink) must
    not count as a move on every pass: the stored path still exists."""
    real = tmp_path / "real" / "projects"
    (real / "proj").mkdir(parents=True)
    copy_fixture("basic-session", real / "proj")
    alias = tmp_path / "alias-projects"
    alias.symlink_to(real)
    idx = SessionIndexer(db_path=tmp_path / "s.db", projects_dirs=[real, alias])
    idx.connect()
    try:
        idx.index_incremental()
        assert idx.index_incremental()["unchanged"] == 2
    finally:
        idx.close()
