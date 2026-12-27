"""The format-drift canary (A5): the known-value list, recording observations, the `sessions doctor format`
report and its acknowledgements."""

from __future__ import annotations

import dataclasses
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime
from functools import cache
from pathlib import Path

try:
    from .records import DriftRow, FormatCoverage, FormatKind, FormatSighting, ObservationRow, row_as, rows_as
    from .sql import FormatSQL
    from .sql import connect as sql_connect
except ImportError:
    from records import DriftRow, FormatCoverage, FormatKind, FormatSighting, ObservationRow, row_as, rows_as
    from sql import FormatSQL
    from sql import connect as sql_connect

KNOWN_FILE = Path(__file__).with_name("format_known.txt")


def parse_known(text: str) -> tuple[tuple[FormatKind, str], ...]:
    """The `kind value` lines of a known-value list, in file order; `#` lines and blank lines are skipped.
    Raises ValueError on a line whose kind isn't a FormatKind or that has no value."""
    out: list[tuple[FormatKind, str]] = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        kind, _, value = line.partition(" ")
        if not value:
            raise ValueError(f"format_known.txt: no value on line {line!r}")
        out.append((FormatKind(kind), value))
    return tuple(out)


@cache
def known_values() -> frozenset[tuple[FormatKind, str]]:
    """The shipped known-value list (D4), read once per process, by path, so script mode finds it too."""
    return frozenset(parse_known(KNOWN_FILE.read_text(encoding="utf-8")))


def record(conn: sqlite3.Connection, session_id: str, sightings: Sequence[FormatSighting]) -> None:
    """Widen or add one `format_observations` row per sighting (D3), inside the caller's transaction, under a
    savepoint (D8): a failed write rolls back to it and warns on stderr, and the caller's rows still commit."""
    # Transaction control, like schema.py's BEGIN IMMEDIATE, stays inline: it isn't a query.
    conn.execute("SAVEPOINT format_observations")
    try:
        for s in sightings:
            params = {
                "kind": s.kind.value,
                "value": s.value,
                "version": s.cc_version,
                "first": s.first_seen,
                "last": s.last_seen,
                "session": session_id,
            }
            if conn.execute(FormatSQL.widen_observation, params).rowcount == 0:
                conn.execute(FormatSQL.insert_observation, params)
    except sqlite3.Error as e:
        try:
            conn.execute("ROLLBACK TO format_observations")
        except sqlite3.Error:
            raise e from None  # SQLite already rolled the whole transaction back (a full disk, say): report that
        conn.execute("RELEASE format_observations")
        print(f"Format observations skipped for {session_id}: {e}", file=sys.stderr)
        return
    conn.execute("RELEASE format_observations")


# -- `sessions doctor format` (D5) ------------------------------------------------------------------------------

OBSERVED_FROM = 16  # the first parser version that records observations: what "Observed" counts
NO_DRIFT = "No format drift: every observed value is known or acknowledged."
NOT_YET = "No format observations yet: run `sessions index`."
HINT = "Look at a sample with `sessions context <sample>`, then mark them reviewed: sessions doctor format --ack"
CHILD_HINT = "A sample shown as <session>/<agent> is a subagent's transcript: `sessions agents <session>` lists them."
REST = " (the rest have no source or archive copy, or weren't re-indexed since upgrading)"
_PART_OF = {FormatKind.SUBTYPE: "/", FormatKind.BLOCK: ":", FormatKind.FIELD: "."}  # separator after the type
_PART_NOUNS = ((FormatKind.FIELD, "field"), (FormatKind.BLOCK, "block"), (FormatKind.SUBTYPE, "subtype"))


def version_key(version: str | None) -> tuple[int, tuple[int, ...], str]:
    """Sort key for Claude Code versions: dotted integers numerically, then non-numeric ones, then None."""
    if version is None:
        return (2, (), "")
    parts = version.split(".")
    if all(p.isdigit() for p in parts):
        return (0, tuple(int(p) for p in parts), "")
    return (1, (), version)


def _merge(kind: FormatKind, value: str, rows: list[ObservationRow]) -> DriftRow:
    """One value's version rows as one report row: earliest first_seen, lowest version, latest sighting's sample."""
    firsts = [r.first_seen for r in rows if r.first_seen]
    latest = max(rows, key=lambda r: (r.last_seen is not None, r.last_seen or ""))
    return DriftRow(
        kind=kind,
        value=value,
        first_seen=min(firsts) if firsts else None,
        version=min((r.cc_version for r in rows), key=version_key),
        sample_session_id=latest.sample_session_id,
        acked_at=rows[0].acked_at,
        parts=(),
    )


def _owner(row: DriftRow, types: Mapping[str, DriftRow]) -> str:
    """The shown type a subtype, block or field belongs to: the longest one its value starts with, followed by its
    kind's separator (a type name may itself hold `.`, `:` or `/`); "" when none."""
    separator = _PART_OF.get(row.kind)
    if separator is None:
        return ""
    return max((t for t in types if row.value.startswith(t + separator)), key=len, default="")


def _fold(shown: list[DriftRow]) -> list[DriftRow]:
    """Count each subtype, block and field of a shown unknown type on that type's row, when both are acknowledged
    or both aren't; a part recorded after its type was acknowledged stays its own row (D5)."""
    types = {r.value: r for r in shown if r.kind is FormatKind.TYPE}
    parts: dict[str, list[tuple[FormatKind, str]]] = {}
    rows: list[DriftRow] = []
    for row in shown:
        host = types.get(_owner(row, types))
        if host is not None and (host.acked_at is None) == (row.acked_at is None):
            parts.setdefault(host.value, []).append((row.kind, row.value))
        else:
            rows.append(row)
    return [
        dataclasses.replace(r, parts=tuple(sorted(parts[r.value])))
        if r.kind is FormatKind.TYPE and r.value in parts
        else r
        for r in rows
    ]


def drift_rows(
    observations: Sequence[ObservationRow], known: frozenset[tuple[FormatKind, str]], *, include_acked: bool
) -> list[DriftRow]:
    """The report's rows: values not on the known list (and not acknowledged, unless include_acked), grouped
    across versions, ordered by first-seen date, kind and value."""
    grouped: dict[tuple[FormatKind, str], list[ObservationRow]] = {}
    for o in observations:
        key = (FormatKind(o.kind), o.value)
        if key not in known:
            grouped.setdefault(key, []).append(o)
    shown = [_merge(k, v, rows) for (k, v), rows in grouped.items()]
    shown = [r for r in shown if include_acked or r.acked_at is None]
    return sorted(_fold(shown), key=lambda r: (r.first_seen is None, (r.first_seen or "")[:10], r.kind, r.value))


def label(row: DriftRow) -> str:
    """The VALUE cell: a type's value with the count of its folded parts, as `tool-sandbox (+14 fields, 1 block)`."""
    counts = [(sum(1 for k, _ in row.parts if k is kind), noun) for kind, noun in _PART_NOUNS]
    shown = [_plural(n, noun) for n, noun in counts if n]
    return f"{row.value} (+{', '.join(shown)})" if shown else row.value


def sample_label(sample_id: str) -> str:
    """A sample's SAMPLE cell: a session id's first 8 characters, or `<parent[:8]>/<agent-id>` for a child key
    (A2 D10), whose first 8 characters would name its parent."""
    session_id, slash, agent_id = sample_id.partition("/")
    return f"{session_id[:8]}/{agent_id}" if slash else sample_id[:8]


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _table(rows: Sequence[DriftRow], show_all: bool) -> list[str]:
    header = ["KIND", "VALUE", "FIRST SEEN", "VERSION", "SAMPLE", *(["ACKED"] if show_all else [])]
    body = [
        [
            r.kind.value,
            label(r),
            (r.first_seen or "?")[:10],
            r.version or "?",
            sample_label(r.sample_session_id),
            *([(r.acked_at or "")[:10]] if show_all else []),
        ]
        for r in rows
    ]
    widths = [max(len(cells[i]) for cells in [header, *body]) for i in range(len(header))]
    return ["  ".join(c.ljust(w) for c, w in zip(cells, widths, strict=True)).rstrip() for cells in [header, *body]]


def report_lines(rows: Sequence[DriftRow], coverage: FormatCoverage, *, show_all: bool) -> list[str]:
    """What `sessions doctor format` prints: the headline, the coverage line, the table and the hint."""
    pending = sum(1 for r in rows if r.acked_at is None)
    are = "is" if pending == 1 else "are"
    headline = f"Format drift: {_plural(pending, 'value')} {are} not in the known list." if pending else NO_DRIFT
    rest = REST if coverage.observed < coverage.indexed else ""
    lines = [headline, f"Observed {coverage.observed:,} of {coverage.indexed:,} indexed sessions{rest}."]
    if rows:
        lines += ["", *_table(rows, show_all)]
    if not pending:
        return lines
    child = any("/" in r.sample_session_id for r in rows if r.acked_at is None)
    return [*lines, "", HINT, *([CHILD_HINT] if child else [])]


def _open(db_path: Path, *, write: bool) -> sqlite3.Connection | None:
    """The DB, read-only or `mode=rw`, never created or migrated; None unless it has both format tables."""
    if not db_path.exists():
        return None
    conn = sql_connect(f"{db_path.absolute().as_uri()}?mode={'rw' if write else 'ro'}", uri=True)
    try:
        if conn.execute(FormatSQL.has_format_tables).fetchone()[0] == 2:
            return conn
    except BaseException:
        conn.close()
        raise
    conn.close()
    return None


def _drift(conn: sqlite3.Connection, *, include_acked: bool) -> list[DriftRow]:
    observed = rows_as(ObservationRow, conn.execute(FormatSQL.observations))
    return drift_rows(observed, known_values(), include_acked=include_acked)


def select_rows(rows: Sequence[DriftRow], names: Sequence[str]) -> tuple[list[DriftRow], list[str]]:
    """The rows `--ack` names (every row when none are named), and a problem line per name that isn't exactly one
    listed row; a name is a value, or `kind:value` when the value alone is ambiguous."""
    if not names:
        return list(rows), []
    chosen: list[DriftRow] = []
    problems: list[str] = []
    for name in names:
        matches = [r for r in rows if name in (r.value, f"{r.kind.value}:{r.value}")]
        if not matches:
            problems.append(f"Not a listed value: {name}")
        elif len(matches) > 1:
            options = ", ".join(f"{r.kind.value}:{r.value}" for r in matches)
            problems.append(f"Ambiguous value: {name} (name one of {options})")
        elif matches[0] not in chosen:
            chosen.append(matches[0])
    return chosen, problems


def _ack(db_path: Path, names: Sequence[str]) -> int:
    """Acknowledge the named rows (every listed row when none are named), each with its folded parts, under the
    write lock; nothing when a name isn't exactly one listed row."""
    conn = _open(db_path, write=True)
    if conn is None:
        print(NOT_YET)
        return 1
    try:
        conn.execute("BEGIN IMMEDIATE")  # recompute the list under the lock: a value recorded since may join it
        chosen, problems = select_rows(_drift(conn, include_acked=False), names)
        if problems:
            conn.rollback()
            print("\n".join([*problems, "Nothing acknowledged."]), file=sys.stderr)
            return 1
        now = datetime.now().isoformat(timespec="seconds")
        values = [(k.value, v, now) for r in chosen for k, v in ((r.kind, r.value), *r.parts)]
        conn.executemany(FormatSQL.ack_value, values)
        conn.commit()
    finally:
        conn.close()
    if not chosen:
        print(NO_DRIFT)
        return 0
    for r in chosen:
        print(f"Acknowledged: {r.kind.value} {label(r)}")
    print(f"Acknowledged {_plural(len(chosen), 'value')}.")
    return 0


def doctor(db_path: Path, *, show_all: bool, ack: tuple[str, ...] | None) -> int:
    """`sessions doctor format [--all] [--ack [VALUE ...]]`; returns the exit code. Never migrates (D5)."""
    if ack is not None:
        return _ack(db_path, ack)
    conn = _open(db_path, write=False)
    if conn is None:
        print(NOT_YET)
        return 0
    try:
        rows = _drift(conn, include_acked=show_all)
        coverage = row_as(FormatCoverage, conn.execute(FormatSQL.coverage, (OBSERVED_FROM,)).fetchone())
    finally:
        conn.close()
    print("\n".join(report_lines(rows, coverage, show_all=show_all)))
    return 0
