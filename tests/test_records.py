"""records.py: the checked row mapping (D2) and TextEnum (D4) of the typed-records change.

The row-mapping tests use test-local dataclasses; the real query records and their column checks
arrive with the queries that return them."""

import json
import sqlite3
from dataclasses import dataclass

import pytest

from session_index.records import TextEnum, row_as, rows_as


@dataclass(frozen=True, slots=True, kw_only=True)
class Pair:
    name: str
    count: int


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def test_row_as_builds_record_from_matching_row() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS count").fetchone()
    assert row_as(Pair, row) == Pair(name="Read", count=3)


def test_row_as_ignores_column_order() -> None:
    row = _conn().execute("SELECT 3 AS count, 'Read' AS name").fetchone()
    assert row_as(Pair, row) == Pair(name="Read", count=3)


def test_row_as_names_missing_and_extra_columns() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS total").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: missing columns ['count']; extra columns ['total']"


def test_row_as_names_only_extra_column() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS count, 1 AS x").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: extra columns ['x']"


def test_row_as_rejects_duplicate_columns() -> None:
    row = _conn().execute("SELECT 'a' AS name, 'b' AS name, 3 AS count").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: duplicate columns ['name']"


def test_row_as_passes_values_through_unconverted() -> None:
    row = _conn().execute("SELECT 3 AS name, '3' AS count").fetchone()
    record = row_as(Pair, row)
    assert (record.name, record.count) == (3, "3")
    assert type(record.name) is int
    assert type(record.count) is str


def test_row_as_names_only_missing_column() -> None:
    row = _conn().execute("SELECT 'Read' AS name").fetchone()
    with pytest.raises(ValueError, match="count") as exc:
        row_as(Pair, row)
    assert "extra" not in str(exc.value)


def test_rows_as_maps_a_cursor() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS count UNION ALL SELECT 'Edit', 1 ORDER BY count")
    assert rows_as(Pair, cursor) == [Pair(name="Edit", count=1), Pair(name="Read", count=3)]


def test_rows_as_checks_columns_even_with_no_rows() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS total WHERE 0")
    with pytest.raises(ValueError) as exc:
        rows_as(Pair, cursor)
    assert str(exc.value) == "Pair: missing columns ['count']; extra columns ['total']"


def test_rows_as_empty_cursor() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS count WHERE 0")
    assert rows_as(Pair, cursor) == []


class Colour(TextEnum):
    RED = "red"
    DARK_BLUE = "dark-blue"


def test_text_enum_str_is_value() -> None:
    assert str(Colour.RED) == "red"


def test_text_enum_format_with_width_is_value() -> None:
    assert format(Colour.RED, "10s") == "red       "
    assert format(Colour.DARK_BLUE, ">10") == " dark-blue"


def test_text_enum_fstring_is_value() -> None:
    assert f"{Colour.RED}|{Colour.DARK_BLUE:12s}|" == "red|dark-blue   |"


def test_text_enum_equals_plain_string() -> None:
    assert Colour.RED == "red"
    assert Colour("dark-blue") is Colour.DARK_BLUE


def test_text_enum_json_dumps_is_value() -> None:
    assert json.dumps([Colour.RED, {"k": Colour.DARK_BLUE}]) == '["red", {"k": "dark-blue"}]'
