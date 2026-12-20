"""The format-drift canary (A5): the known-value list, and (from later groups) recording observations, the
`sessions doctor format` report, acknowledgements and the SessionEnd notice."""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Sequence
from functools import cache
from pathlib import Path

try:
    from .records import FormatKind, FormatSighting
    from .sql import FormatSQL
except ImportError:
    from records import FormatKind, FormatSighting
    from sql import FormatSQL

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
