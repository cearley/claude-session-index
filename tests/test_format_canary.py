"""The format-drift canary (A5): the known list, recording observations, `sessions doctor format`, `--ack` and
the SessionEnd notice. Expected values are written out from the specs, not computed by the code under test."""

import contextlib
import io
import json
import sqlite3
from pathlib import Path

import pytest

from session_index import archive_admin, format_canary, format_shape, parsing
from session_index.indexer import PARSER_VERSION, SessionIndexer
from session_index.records import FormatKind
from tests.conftest import FIXTURES_DIR, copy_fixture, read_entries
from tests.test_archive import SID, archive_dir, idx, session
from tests.test_archive_reads import move_away
from tests.test_index_rows_golden import _dump, _index_all_fixtures

__all__ = ["archive_dir", "idx", "session"]  # fixtures shared with test_archive.py

DRIFT_FIXTURE = "format_drift"

# Values only the synthetic fixtures produce: they copy a user entry's fields onto `custom-title` and `summary`
# entries. Kept here, never in the shipped list, where they could hide real drift (D4).
FIXTURE_ONLY = {
    (FormatKind.FIELD, f"{entry_type}.{key}")
    for entry_type in ("custom-title", "summary")
    for key in ("cwd", "entrypoint", "gitBranch", "isSidechain", "parentUuid", "timestamp", "userType", "uuid", "version")
} | {(FormatKind.FIELD, "summary.sessionId")}


def _observe_fixture(path: Path) -> set[tuple[FormatKind, str]]:
    entries = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    facts = parsing.scan_transcript(entries, 30)
    return {(s.kind, s.value) for s in format_shape.observe(entries, facts.cc_version, facts.start_time)}


def test_known_list_is_sorted_unique_and_typed() -> None:
    lines = [ln for ln in format_canary.KNOWN_FILE.read_text().splitlines() if ln and not ln.startswith("#")]
    assert lines == sorted(lines)
    assert len(lines) == len(set(lines))
    parsed = format_canary.parse_known("\n".join(lines))
    assert {kind for kind, _ in parsed} == set(FormatKind)
    assert len(format_canary.known_values()) == len(lines)


def test_parse_known_rejects_bad_lines() -> None:
    with pytest.raises(ValueError, match="bogus"):
        format_canary.parse_known("bogus value")
    with pytest.raises(ValueError, match="no value"):
        format_canary.parse_known("type")


def test_fixture_values_are_all_known() -> None:
    unknown = set()
    for path in sorted(FIXTURES_DIR.glob("*.jsonl")):
        if path.stem != DRIFT_FIXTURE:
            unknown |= _observe_fixture(path) - format_canary.known_values() - FIXTURE_ONLY
    assert unknown == set()


# --- recording observations during parses (group 3) ------------------------------------------------------------

Observed = dict[tuple[str, str, str | None], tuple[str | None, str | None, str]]


def _observations(conn: sqlite3.Connection) -> Observed:
    """(kind, value, version) -> (first_seen, last_seen, sample_session_id)."""
    rows = conn.execute(
        "SELECT kind, value, cc_version, first_seen, last_seen, sample_session_id FROM format_observations"
    )
    return {(r[0], r[1], r[2]): (r[3], r[4], r[5]) for r in rows}


def _entry(entry_type: str, ts: str | None, version: str | None, text: str = "hello") -> dict[str, object]:
    entry: dict[str, object] = {"type": entry_type, "message": {"role": entry_type, "content": text}}
    if ts is not None:
        entry["timestamp"] = ts
    if version is not None:
        entry["version"] = version
    return entry


def _write(project_dir: Path, sid: str, entries: list[dict[str, object]]) -> Path:
    path = project_dir / f"{sid}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def test_unknown_type_and_field_are_recorded(indexer: SessionIndexer, project_dir: Path) -> None:
    copy_fixture(DRIFT_FIXTURE, project_dir)
    assert indexer.index_incremental()["indexed"] == 1
    seen = _observations(indexer.conn)
    assert seen[("type", "tool-sandbox", "9.9.9")] == (
        "2026-12-01T10:00:06.000Z",
        "2026-12-01T10:00:06.000Z",
        DRIFT_FIXTURE,
    )
    assert seen[("field", "assistant.driftHint", "9.9.9")][2] == DRIFT_FIXTURE
    assert {version for _, _, version in seen} == {"9.9.9"}


def test_empty_version_is_no_version(indexer: SessionIndexer, project_dir: Path) -> None:
    _write(project_dir, "empty-version", [_entry("user", "2026-02-01T10:00:00Z", "")])
    _write(project_dir, "no-version", [_entry("user", "2026-02-02T10:00:00Z", None)])
    assert indexer.index_incremental() == {"checked": 2, "indexed": 2, "unchanged": 0, "errors": 0}
    users = {k: v for k, v in _observations(indexer.conn).items() if k[:2] == ("type", "user")}
    assert users == {("type", "user", None): ("2026-02-01T10:00:00Z", "2026-02-02T10:00:00Z", "no-version")}


def test_reparse_does_not_duplicate_observations(indexer: SessionIndexer, project_dir: Path) -> None:
    copy_fixture("basic-session", project_dir)
    indexer.index_incremental()
    first = _observations(indexer.conn)
    assert first
    with contextlib.redirect_stdout(io.StringIO()):
        indexer.backfill_all(force=True)
    assert _observations(indexer.conn) == first
    count = indexer.conn.execute("SELECT count(*) FROM format_observations").fetchone()[0]
    assert count == len(first)


def test_latest_sighting_is_the_sample(indexer: SessionIndexer, project_dir: Path) -> None:
    _write(project_dir, "early", [_entry("user", "2026-01-01T10:00:00Z", "2.1.1")])
    indexer.index_incremental()
    _write(project_dir, "late", [_entry("user", "2026-02-01T10:00:00Z", "2.1.1")])
    indexer.index_incremental()
    expected = ("2026-01-01T10:00:00Z", "2026-02-01T10:00:00Z", "late")
    assert _observations(indexer.conn)[("type", "user", "2.1.1")] == expected
    (project_dir / "early.jsonl").write_text((project_dir / "early.jsonl").read_text() + "\n")  # re-parse early
    indexer.index_incremental()
    assert _observations(indexer.conn)[("type", "user", "2.1.1")] == expected


def test_timeless_sighting_keeps_times(indexer: SessionIndexer, project_dir: Path) -> None:
    _write(project_dir, "timed", [_entry("user", "2026-01-01T10:00:00Z", "2.1.1")])
    indexer.index_incremental()
    before = _observations(indexer.conn)[("type", "user", "2.1.1")]
    _write(project_dir, "timeless", [_entry("user", None, "2.1.1")])
    assert indexer.index_incremental()["indexed"] == 1
    assert _observations(indexer.conn)[("type", "user", "2.1.1")] == before


def test_observations_survive_deletion_and_prune(idx: SessionIndexer, session: Path, archive_dir: Path) -> None:
    copy_fixture("events-session", session.parent)  # prune skips a projects dir with no transcripts left
    idx.index_incremental()
    before = _observations(idx.db)
    assert before
    session.unlink()
    idx.db.execute("UPDATE sessions SET end_time = '2000-01-01T00:00:00Z'")
    idx.db.execute("UPDATE archive_files SET source_mtime_ns = 0")
    idx.db.commit()
    assert archive_admin.prune(idx.db, archive_dir, 1) == []
    assert {r[0] for r in idx.db.execute("SELECT DISTINCT session_id FROM archive_files")} == {"events-session"}
    idx.index_incremental()
    assert _observations(idx.db) == before


def test_rebuild_from_archive_records_observations(idx: SessionIndexer, session: Path, tmp_path: Path) -> None:
    idx.index_incremental()
    parsed = _observations(idx.db)
    assert {sample for _, _, sample in parsed.values()} == {SID}
    move_away(session, tmp_path)
    idx.db.execute("DELETE FROM format_observations")
    idx.db.execute("UPDATE sessions SET parser_version = ?", (PARSER_VERSION - 1,))
    idx.db.commit()
    assert idx.index_incremental()["indexed"] == 1
    assert _observations(idx.db) == parsed


def test_upgrade_observes_disk_and_archived_sessions(
    tmp_path: Path, projects_root: Path, project_dir: Path, archive_dir: Path
) -> None:
    on_disk = copy_fixture("basic-session", project_dir)
    archived = copy_fixture("events-session", project_dir)
    db = tmp_path / "upgrade.db"
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root], archive_dir=archive_dir)
    idx.connect()
    idx.index_incremental()
    idx.close()
    move_away(archived, tmp_path)
    conn = sqlite3.connect(db)  # what a parser-15 release left: no observation tables, every row stamped 15
    conn.executescript(
        "DROP TABLE format_observations; DROP TABLE format_reviews; PRAGMA user_version = 15; "
        "UPDATE sessions SET parser_version = 15;"
    )
    conn.close()
    idx = SessionIndexer(db_path=db, projects_dirs=[projects_root], archive_dir=archive_dir)
    idx.connect()
    try:
        assert idx.index_incremental()["indexed"] == 2
        versions = idx.db.execute("SELECT parser_version FROM sessions").fetchall()
        assert [v[0] for v in versions] == [PARSER_VERSION, PARSER_VERSION] == [16, 16]
        seen = {(kind, value, version) for kind, value, version in _observations(idx.db)}
        for fixture in (on_disk, FIXTURES_DIR / "events-session.jsonl"):
            entries = read_entries(fixture)
            facts = parsing.scan_transcript(entries, 30)
            observed = format_shape.observe(entries, facts.cc_version, facts.start_time)
            assert {(s.kind.value, s.value, s.cc_version) for s in observed} <= seen, fixture.name
    finally:
        idx.close()


def test_failed_upsert_rolls_back_observations(indexer: SessionIndexer, project_dir: Path) -> None:
    copy_fixture("compaction-session", project_dir)
    indexer.conn.execute(
        "CREATE TEMP TRIGGER fail_topics BEFORE INSERT ON session_topics BEGIN SELECT RAISE(ABORT, 'boom'); END"
    )
    with contextlib.redirect_stderr(io.StringIO()) as err:
        assert indexer.index_incremental()["errors"] == 1
    assert "boom" in err.getvalue()
    assert indexer.conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
    assert _observations(indexer.conn) == {}


def test_observation_failure_keeps_session_rows(indexer: SessionIndexer, project_dir: Path) -> None:
    copy_fixture("basic-session", project_dir)
    indexer.conn.execute(
        "CREATE TEMP TRIGGER fail_obs BEFORE INSERT ON format_observations BEGIN SELECT RAISE(ABORT, 'obs boom'); END"
    )
    with contextlib.redirect_stderr(io.StringIO()) as err:
        assert indexer.index_incremental() == {"checked": 1, "indexed": 1, "unchanged": 0, "errors": 0}
    assert err.getvalue().splitlines() == ["Format observations skipped for basic-session: obs boom"]
    assert indexer.conn.execute("SELECT count(*) FROM session_tools").fetchone()[0] > 0
    assert _observations(indexer.conn) == {}


def test_observing_changes_no_other_rows(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    observed = _dump(_index_all_fixtures(tmp_path / "on"), tmp_path / "on")
    with monkeypatch.context() as m:
        m.setattr(format_shape, "observe", lambda *_a, **_kw: ())
        unobserved_db = _index_all_fixtures(tmp_path / "off")
    assert sqlite3.connect(unobserved_db).execute("SELECT count(*) FROM format_observations").fetchone()[0] == 0
    assert _dump(unobserved_db, tmp_path / "off") == observed
    copies = "SELECT session_id, is_transcript, source_size, sha256, members, tail_sha256 FROM archive_files ORDER BY 1, 2"
    on = sqlite3.connect(tmp_path / "on" / "sessions.db").execute(copies).fetchall()
    assert on and sqlite3.connect(unobserved_db).execute(copies).fetchall() == on


def test_record_reports_the_error_when_sqlite_rolled_back_the_transaction(tmp_path: Path) -> None:
    """When SQLite has already ended the transaction (a full disk, say), the savepoint is gone: the original
    error, not 'no such savepoint', reaches the caller."""
    conn = sqlite3.connect(tmp_path / "s.db")
    conn.execute("CREATE TABLE format_observations (kind, value, cc_version, first_seen, last_seen, sample_session_id)")
    conn.execute("CREATE TABLE t (x)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.execute(
        "CREATE TEMP TRIGGER fail BEFORE INSERT ON format_observations BEGIN SELECT RAISE(ROLLBACK, 'disk full'); END"
    )
    sighting = format_shape.observe([{"type": "user"}], None, None)
    with pytest.raises(sqlite3.IntegrityError, match="disk full"):
        format_canary.record(conn, "sid", sighting)
    assert not conn.in_transaction
