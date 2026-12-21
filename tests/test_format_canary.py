"""The format-drift canary (A5): the known list, recording observations, `sessions doctor format`, `--ack` and
the whole path through the SessionEnd hook. Expected values are written out from the specs, not computed by the
code under test."""

import contextlib
import datetime
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import archive_admin, cli, format_canary, format_shape, parsing
from session_index.indexer import PARSER_VERSION, SessionIndexer
from session_index.records import FormatCoverage, FormatKind, ObservationRow
from tests.conftest import FIXTURES_DIR, copy_fixture, fixture_path, read_entries
from tests.test_archive import SID, archive_dir, idx, session
from tests.test_archive_reads import move_away
from tests.test_index_rows_golden import _dump, _index_all_fixtures
from tests.test_schema_migrations import _at_step_15

__all__ = ["archive_dir", "idx", "session"]  # fixtures shared with test_archive.py

DRIFT_FIXTURE = "format_drift"

# Values only the synthetic fixtures produce: they copy a user entry's fields onto `custom-title` and `summary`
# entries. Kept here, never in the shipped list, where they could hide real drift (D4).
FIXTURE_ONLY = {
    (FormatKind.FIELD, f"{entry_type}.{key}")
    for entry_type in ("custom-title", "summary")
    for key in (
        "cwd",
        "entrypoint",
        "gitBranch",
        "isSidechain",
        "parentUuid",
        "timestamp",
        "userType",
        "uuid",
        "version",
    )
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
    # The fixture's subagent transcript is a child (A2), so some samples are its key; the rebuild restores both.
    assert {sample for _, _, sample in parsed.values()} == {SID, f"{SID}/a1"}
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
        assert [v[0] for v in versions] == [PARSER_VERSION, PARSER_VERSION] == [18, 18]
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
    copies = (
        "SELECT session_id, is_transcript, source_size, sha256, members, tail_sha256 FROM archive_files ORDER BY 1, 2"
    )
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


# --- `sessions doctor format` and `--ack` (group 4) ------------------------------------------------------------

NO_DRIFT = "No format drift: every observed value is known or acknowledged."
NOT_YET = "No format observations yet: run `sessions index`."


def _doctor(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str
) -> tuple[int, str, str]:
    """`sessions doctor format <args>` through cli.main: (exit code, stdout, stderr)."""
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), "doctor", "format", *args])
    code = 0
    try:
        cli.main()
    except SystemExit as e:
        code = int(e.code or 0)
    out, err = capsys.readouterr()
    return code, out, err


def _table(out: str) -> list[list[str]]:
    """The report's table rows below its KIND header, split on runs of two or more spaces."""
    lines = out.splitlines()
    if not any(ln.startswith("KIND") for ln in lines):
        return []
    start = next(i for i, ln in enumerate(lines) if ln.startswith("KIND")) + 1
    rows = []
    for ln in lines[start:]:
        if not ln.strip():
            break
        rows.append(re.split(r"\s{2,}", ln.strip()))
    return rows


def _observe_row(conn: sqlite3.Connection, kind: str, value: str, version: str | None, first: str, sid: str) -> None:
    conn.execute(
        "INSERT INTO format_observations (kind, value, cc_version, first_seen, last_seen, sample_session_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (kind, value, version, first, first, sid),
    )
    conn.commit()


@pytest.fixture
def drift(indexer: SessionIndexer, project_dir: Path) -> Path:
    """The drift fixture, indexed; the DB's path."""
    copy_fixture(DRIFT_FIXTURE, project_dir)
    indexer.index_incremental()
    return indexer.db_path


DRIFT_ROWS = [  # same date, so ordered by kind, then value
    ["field", "assistant.driftHint", "2026-12-01", "9.9.9", "format_d"],
    ["type", "tool-sandbox (+6 fields)", "2026-12-01", "9.9.9", "format_d"],
]


def test_doctor_format_reports_drift_fixture(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = _doctor(monkeypatch, capsys, drift)
    assert code == 0
    lines = out.splitlines()
    assert lines[:2] == ["Format drift: 2 values are not in the known list.", "Observed 1 of 1 indexed sessions."]
    assert lines[3].split() == ["KIND", "VALUE", "FIRST", "SEEN", "VERSION", "SAMPLE"]
    assert _table(out) == DRIFT_ROWS
    assert "sandboxId" not in out
    assert lines[-1] == (
        "Look at a sample with `sessions context <sample>`, then mark them reviewed: sessions doctor format --ack"
    )


def test_lowest_version_compares_numerically(
    indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for version, first, sid in (
        ("2.1.10", "2026-03-01T00:00:00Z", "ten-session"),
        ("2.1.9", "2026-02-01T00:00:00Z", "nine-session"),
        ("nightly", "2026-04-01T00:00:00Z", "nightly-session"),
    ):
        _observe_row(indexer.conn, "field", "user.brandNew", version, first, sid)
    _, out, _ = _doctor(monkeypatch, capsys, indexer.db_path)
    assert _table(out) == [["field", "user.brandNew", "2026-02-01", "2.1.9", "nightly-"]]


def test_doctor_format_without_drift(
    indexer: SessionIndexer, project_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copy_fixture("basic-session", project_dir)
    indexer.index_incremental()
    assert _doctor(monkeypatch, capsys, indexer.db_path) == (
        0,
        f"{NO_DRIFT}\nObserved 1 of 1 indexed sessions.\n",
        "",
    )


def test_coverage_counts_observed_sessions(
    indexer: SessionIndexer, project_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copy_fixture("basic-session", project_dir)
    copy_fixture("events-session", project_dir)
    indexer.index_incremental()
    indexer.conn.execute("UPDATE sessions SET parser_version = 15 WHERE session_id = 'events-session'")
    indexer.conn.commit()
    _, out, _ = _doctor(monkeypatch, capsys, indexer.db_path)
    assert out.splitlines()[1] == (
        "Observed 1 of 2 indexed sessions (the rest have no source or archive copy, "
        "or weren't re-indexed since upgrading)."
    )


def _step_15_db(tmp_path: Path, projects_root: Path) -> Path:
    db = tmp_path / "old.db"
    _at_step_15(db, projects_root)
    return db


def _schema_state(db: Path) -> tuple[int, list[str]]:
    conn = sqlite3.connect(db)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'format_%'")]
        return conn.execute("PRAGMA user_version").fetchone()[0], tables
    finally:
        conn.close()


def test_doctor_format_on_unmigrated_db(
    tmp_path: Path, projects_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _step_15_db(tmp_path, projects_root)
    assert _doctor(monkeypatch, capsys, db) == (0, f"{NOT_YET}\n", "")
    assert _doctor(monkeypatch, capsys, db, "--all") == (0, f"{NOT_YET}\n", "")
    assert _schema_state(db) == (15, [])


def test_doctor_is_a_subcommand(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "doctor" in cli.SUBCOMMANDS
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert out.startswith("Format drift:")


def test_ack_all_clears_the_report(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _doctor(monkeypatch, capsys, drift, "--ack") == (
        0,
        "Acknowledged: field assistant.driftHint\n"
        "Acknowledged: type tool-sandbox (+6 fields)\n"
        "Acknowledged 2 values.\n",
        "",
    )
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert out == f"{NO_DRIFT}\nObserved 1 of 1 indexed sessions.\n"
    _, out, _ = _doctor(monkeypatch, capsys, drift, "--all")
    today = datetime.date.today().isoformat()
    assert out.splitlines()[3].split() == ["KIND", "VALUE", "FIRST", "SEEN", "VERSION", "SAMPLE", "ACKED"]
    assert _table(out) == [[*row, today] for row in DRIFT_ROWS]


def test_ack_named_value_only(drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = _doctor(monkeypatch, capsys, drift, "--ack", "assistant.driftHint")
    assert (code, out) == (0, "Acknowledged: field assistant.driftHint\nAcknowledged 1 value.\n")
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert _table(out) == DRIFT_ROWS[1:]


def test_ack_named_type_covers_its_parts(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _doctor(monkeypatch, capsys, drift, "--ack", "tool-sandbox")[0] == 0
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert _table(out) == DRIFT_ROWS[:1]
    assert "tool-sandbox" not in out


def _drift_copy(project_dir: Path, sid: str, version: str, extra: dict[str, object] | None = None) -> None:
    """The drift fixture under another session id and version, its tool-sandbox entry given `extra` fields."""
    entries = read_entries(fixture_path(DRIFT_FIXTURE))
    for e in entries:
        e["version"] = version
        if e["type"] == "tool-sandbox":
            e.update(extra or {})
    _write(project_dir, sid, entries)


def test_ack_covers_later_versions(
    drift: Path,
    indexer: SessionIndexer,
    project_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _doctor(monkeypatch, capsys, drift, "--ack")
    _drift_copy(project_dir, "drift-later", "9.9.10")
    indexer.index_incremental()
    assert ("type", "tool-sandbox", "9.9.10") in _observations(indexer.conn)
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert out.startswith(NO_DRIFT)


def test_new_field_on_acked_type_is_reported(
    drift: Path,
    indexer: SessionIndexer,
    project_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _doctor(monkeypatch, capsys, drift, "--ack")
    _drift_copy(project_dir, "drift-quota", "9.9.10", {"quota": 3})
    indexer.index_incremental()
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert out.splitlines()[0] == "Format drift: 1 value is not in the known list."
    assert _table(out) == [["field", "tool-sandbox.quota", "2026-12-01", "9.9.10", "drift-qu"]]


def test_ack_unlisted_value_acks_nothing(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = _doctor(monkeypatch, capsys, drift, "--ack", "assistant.driftHint", "nope")
    assert (code, out) == (1, "")
    assert "nope" in err and "assistant.driftHint" not in err
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert _table(out) == DRIFT_ROWS


def test_ack_ambiguous_value_needs_its_kind(
    drift: Path, indexer: SessionIndexer, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _observe_row(indexer.conn, "type", "twin", "1.0.0", "2026-01-01T00:00:00Z", "s1")
    _observe_row(indexer.conn, "block", "twin", "1.0.0", "2026-01-02T00:00:00Z", "s2")
    code, out, err = _doctor(monkeypatch, capsys, indexer.db_path, "--ack", "twin")
    assert (code, out) == (1, "")
    assert "block:twin" in err and "type:twin" in err
    assert _doctor(monkeypatch, capsys, indexer.db_path, "--ack", "block:twin")[1] == (
        "Acknowledged: block twin\nAcknowledged 1 value.\n"
    )
    _, out, _ = _doctor(monkeypatch, capsys, indexer.db_path)
    assert [row[:2] for row in _table(out)] == [["type", "twin"], *[row[:2] for row in DRIFT_ROWS]]


def test_ack_never_migrates(
    tmp_path: Path, projects_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    db = _step_15_db(tmp_path, projects_root)
    assert _doctor(monkeypatch, capsys, db, "--ack") == (1, f"{NOT_YET}\n", "")
    assert _schema_state(db) == (15, [])


def _obs(kind: str, value: str, first: str | None = "2026-01-01T00:00:00Z", acked: str | None = None) -> ObservationRow:
    return ObservationRow(
        kind=kind,
        value=value,
        cc_version="1.0",
        first_seen=first,
        last_seen=first,
        sample_session_id="s",
        acked_at=acked,
    )


def test_parts_fold_into_the_longest_matching_type() -> None:
    """A type's name can hold the separator: `foo.bar.x` is a field of type `foo.bar`, not of type `foo`."""
    rows = format_canary.drift_rows(
        [_obs("type", "foo"), _obs("type", "foo.bar"), _obs("field", "foo.bar.x"), _obs("field", "foo.y")],
        frozenset(),
        include_acked=False,
    )
    assert [(r.value, r.parts) for r in rows] == [
        ("foo", ((FormatKind.FIELD, "foo.y"),)),
        ("foo.bar", ((FormatKind.FIELD, "foo.bar.x"),)),
    ]


def test_rows_order_by_date_with_undated_last() -> None:
    rows = format_canary.drift_rows(
        [
            _obs("type", "undated", first=None),
            _obs("type", "later", first="2026-03-01T00:00:00Z"),
            _obs("type", "earlier", first="2026-02-01T23:59:59Z"),
        ],
        frozenset(),
        include_acked=False,
    )
    assert [r.value for r in rows] == ["earlier", "later", "undated"]
    lines = format_canary.report_lines(rows, FormatCoverage(indexed=1, observed=1), show_all=False)
    assert lines[-3].split() == ["type", "undated", "?", "1.0", "s"]


def test_all_shows_an_acked_type_beside_its_new_field() -> None:
    rows = format_canary.drift_rows(
        [
            _obs("type", "t", acked="2026-01-05T00:00:00"),
            _obs("field", "t.a", acked="2026-01-05T00:00:00"),
            _obs("field", "t.new"),
        ],
        frozenset(),
        include_acked=True,
    )
    table = format_canary.report_lines(rows, FormatCoverage(indexed=1, observed=1), show_all=True)[4:-2]
    assert [re.split(r"\s{2,}", ln) for ln in table] == [
        ["field", "t.new", "2026-01-01", "1.0", "s"],
        ["type", "t (+1 field)", "2026-01-01", "1.0", "s", "2026-01-05"],
    ]


def test_bare_ack_with_nothing_listed(
    indexer: SessionIndexer, project_dir: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    copy_fixture("basic-session", project_dir)
    indexer.index_incremental()
    assert _doctor(monkeypatch, capsys, indexer.db_path, "--ack") == (0, f"{NO_DRIFT}\n", "")


def test_listing_opens_the_db_read_only(
    drift: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With the DB file and its folder read-only, a listing still works (a writer would fail), and --ack can't."""
    files = [drift, *drift.parent.glob(f"{drift.name}-*")]
    for f in files:
        f.chmod(0o444)
    drift.parent.chmod(0o555)
    try:
        code, out, _ = _doctor(monkeypatch, capsys, drift)
        assert (code, _table(out)) == (0, DRIFT_ROWS)
        with pytest.raises(sqlite3.OperationalError):
            _doctor(monkeypatch, capsys, drift, "--ack")
    finally:
        drift.parent.chmod(0o755)
        for f in files:
            f.chmod(0o644)


# --- the whole path (roadmap acceptance) ------------------------------------------------------------------------

REPO = Path(__file__).resolve().parents[1]


def _hook_session_end(tmp_path: Path, projects_root: Path, db: Path, sid: str, *, by_path: bool) -> tuple[str, str]:
    """The SessionEnd hook as a child process, as a module or run by path (script mode): (stdout, stderr)."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR" and not k.startswith("SESSION_INDEX_")}
    env |= {
        "PYTHONPATH": str(REPO),  # the checkout, not whatever session_index is installed
        "HOME": str(home),
        "SESSION_INDEX_PROJECTS": str(projects_root),
        "SESSION_INDEX_DB": str(db),
        "SESSION_INDEX_TOPICS": str(tmp_path / "topics"),
        "SESSION_INDEX_ARCHIVE": str(tmp_path / "hook-archive"),
    }
    hook = [str(REPO / "session_index" / "topic_capture.py")] if by_path else ["-m", "session_index.topic_capture"]
    done = subprocess.run(
        [sys.executable, *hook, "SessionEnd"],
        input=json.dumps({"session_id": sid}),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout, done.stderr


@pytest.mark.parametrize("by_path", [False, True], ids=["module", "script-mode"])
def test_drift_fixture_end_to_end(
    by_path: bool,
    drift: Path,
    indexer: SessionIndexer,
    tmp_path: Path,
    projects_root: Path,
    project_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Roadmap acceptance (format-canary): a pass records the drift fixture's values and the report lists them;
    once acknowledged, a newer version of them, recorded by the SessionEnd hook's re-index, isn't reported, and the
    hook prints nothing throughout."""
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert _table(out) == DRIFT_ROWS
    assert _hook_session_end(tmp_path, projects_root, drift, DRIFT_FIXTURE, by_path=by_path) == ("", "")
    topics = "SELECT count(*) FROM session_topics WHERE session_id = ? AND source = 'hook_session_end'"
    assert indexer.conn.execute(topics, (DRIFT_FIXTURE,)).fetchone()[0] == 1  # the hook found the transcript
    assert _doctor(monkeypatch, capsys, drift, "--ack")[0] == 0
    _drift_copy(project_dir, "drift-newer", "9.9.10")
    assert _hook_session_end(tmp_path, projects_root, drift, "drift-newer", by_path=by_path) == ("", "")
    assert ("type", "tool-sandbox", "9.9.10") in _observations(indexer.conn)
    _, out, _ = _doctor(monkeypatch, capsys, drift)
    assert out.startswith(NO_DRIFT)


def test_child_values_recorded(
    indexer: SessionIndexer, projects_root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A2 D10: a value only a subagent transcript holds is recorded with the child as its sample, printed as
    `<session[:8]>/<agent id>`, with the `sessions agents` hint."""
    project = "-Users-testuser-work-demo-project"
    session = "5ab0c0de-0000-4000-8000-0000000000a2"
    shutil.copytree(FIXTURES_DIR / "subagents" / project, projects_root / project)
    child = projects_root / project / session / "subagents" / "agent-a2f0002.jsonl"
    with child.open("a") as f:
        f.write(json.dumps({"type": "child-only-entry", "timestamp": "2026-11-02T10:05:00.000Z"}) + "\n")
    indexer.index_incremental()
    assert _observations(indexer.db)[("type", "child-only-entry", "2.1.120")][2] == f"{session}/a2f0002"
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(indexer.db_path), "doctor", "format"])
    cli.main()
    out = capsys.readouterr().out
    row = next(ln for ln in out.splitlines() if "child-only-entry" in ln)
    assert row.split()[-1] == "5ab0c0de/a2f0002"
    assert format_canary.CHILD_HINT in out
    assert "Observed 1 of 1 indexed sessions" in out  # coverage still counts sessions only


def test_sample_label() -> None:
    assert format_canary.sample_label("5ab0c0de-0000-4000-8000-0000000000a2") == "5ab0c0de"
    assert format_canary.sample_label("5ab0c0de-0000-4000-8000-0000000000a2/aux-writer-7f") == "5ab0c0de/aux-writer-7f"
