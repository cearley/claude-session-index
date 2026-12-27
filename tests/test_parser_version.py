"""F0: parser_version carries out DOMAIN.md invariant 2 — a parser logic change must
re-parse existing rows even when the underlying file's hash hasn't changed.
"""

from session_index import indexer as indexer_module
from tests.conftest import copy_fixture


def test_parser_version_column_exists_after_connect(indexer):
    cols = [r[1] for r in indexer.conn.execute("PRAGMA table_info(sessions)")]
    assert "parser_version" in cols


def test_fresh_index_stamps_current_parser_version(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))
    row = indexer.conn.execute(
        "SELECT parser_version FROM sessions WHERE session_id=?", (path.stem,)
    ).fetchone()
    assert row["parser_version"] == indexer_module.PARSER_VERSION


def test_backfill_skips_unchanged_hash_and_current_version(indexer, project_dir):
    copy_fixture("basic-session", project_dir)
    first = indexer.backfill_all()
    assert first["indexed"] == 1
    second = indexer.backfill_all()
    assert second["indexed"] == 0
    assert second["skipped"] == 1


def test_backfill_reparses_when_stored_version_is_stale(indexer, project_dir, monkeypatch):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    # Simulate an old row indexed by a prior parser version.
    indexer.conn.execute(
        "UPDATE sessions SET parser_version=0 WHERE session_id=?", (path.stem,)
    )
    indexer.conn.commit()

    stats = indexer.backfill_all()
    assert stats["indexed"] == 1
    assert stats["skipped"] == 0

    row = indexer.conn.execute(
        "SELECT parser_version FROM sessions WHERE session_id=?", (path.stem,)
    ).fetchone()
    assert row["parser_version"] == indexer_module.PARSER_VERSION


def test_backfill_reparses_null_version_rows_from_before_the_column_existed(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))
    indexer.conn.execute(
        "UPDATE sessions SET parser_version=NULL WHERE session_id=?", (path.stem,)
    )
    indexer.conn.commit()

    stats = indexer.backfill_all()
    assert stats["indexed"] == 1


def test_force_reparses_everything_regardless_of_hash_or_version(indexer, project_dir):
    copy_fixture("basic-session", project_dir)
    indexer.backfill_all()
    forced = indexer.backfill_all(force=True)
    assert forced["indexed"] == 1
    assert forced["skipped"] == 0


def test_warns_on_cross_environment_session_id_collision(indexer, project_dir, capsys):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))
    capsys.readouterr()

    # Re-index the same session_id as if it came from a different environment.
    data = indexer._parse_session(path, source_env="/some/other/.claude-other/projects")
    indexer._upsert_session(data)

    captured = capsys.readouterr()
    assert "WARNING" in captured.err
    assert path.stem in captured.err


def test_no_warning_when_same_environment_reindexes(indexer, project_dir, capsys):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))
    capsys.readouterr()

    data = indexer._parse_session(path, source_env=str(project_dir.parent))
    indexer._upsert_session(data)

    captured = capsys.readouterr()
    assert "WARNING" not in captured.err
