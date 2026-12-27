"""The checked row mapping (D2) and the closed string sets (D4) of the typed records."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import fields
from enum import Enum
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

R = TypeVar("R", bound="DataclassInstance")


def check_columns(cls: type[DataclassInstance], columns: Sequence[str]) -> list[str]:
    """The record's field names, once the columns are exactly those fields, each once.

    Raises ValueError naming any duplicate, missing and extra columns otherwise."""
    names = [f.name for f in fields(cls)]
    duplicates = sorted({c for c in columns if columns.count(c) > 1})
    missing = [n for n in names if n not in columns]
    extra = [c for c in columns if c not in names]
    problems = [
        f"{label} columns {cols}"
        for label, cols in (("duplicate", duplicates), ("missing", missing), ("extra", extra))
        if cols
    ]
    if problems:
        raise ValueError(f"{cls.__name__}: {'; '.join(problems)}")
    return names


def row_as(cls: type[R], row: sqlite3.Row) -> R:
    """Build a row record from a row whose columns are exactly the record's fields (check_columns).

    Values are passed through as SQLite returned them."""
    names = check_columns(cls, row.keys())
    return cls(**{n: row[n] for n in names})


def rows_as(cls: type[R], cursor: sqlite3.Cursor) -> list[R]:
    """Map every row of a cursor through the record, checking its columns once, even with no rows."""
    names = check_columns(cls, [d[0] for d in cursor.description])
    rows: list[sqlite3.Row] = cursor.fetchall()
    return [cls(**{n: row[n] for n in names}) for row in rows]


class TextEnum(str, Enum):
    """A closed string set whose members print as their value.

    For a plain `str, Enum` member, str() gives `Class.MEMBER` on every version, and format() gives the
    value on 3.10-3.11 but `Class.MEMBER` on 3.12+. These keep both the value everywhere."""

    def __str__(self) -> str:
        return str.__str__(self)

    def __format__(self, format_spec: str) -> str:
        return str.__format__(self, format_spec)


class ActivityDim(TextEnum):
    """A `sessions activity --by` dimension; `--by` takes one or both, in either order."""

    DAY = "day"
    PROJECT = "project"


class ActivityFormat(TextEnum):
    """`sessions activity --format`, in the CLI's order."""

    TABLE = "table"
    CSV = "csv"
    JSON = "json"
    MD = "md"
    FRESHBOOKS = "freshbooks"


class CostGrouping(TextEnum):
    """`sessions cost --by`, in the CLI's order."""

    PROJECT = "project"
    MODEL = "model"
    ENV = "env"
    DAY = "day"


class FrictionGrouping(TextEnum):
    """`sessions friction --by`, in the CLI's order."""

    PROJECT = "project"
    SKILL = "skill"
