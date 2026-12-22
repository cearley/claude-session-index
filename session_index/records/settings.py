"""The resolved settings (A0d D5): `config.json` checked against one table of field checkers."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import cast


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_positive_int(value: object) -> bool:
    return _is_int(value) and cast("int", value) >= 1


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_positive_number(value: object) -> bool:
    return _is_number(value) and math.isfinite(cast("float", value)) and cast("float", value) > 0  # json reads Infinity


def _is_str_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in cast("list[object]", value))


def _is_str_or_str_list(value: object) -> bool:
    return _is_str(value) or _is_str_list(value)


def _is_map_of(value: object, accepts: Callable[[object], bool]) -> bool:
    return isinstance(value, dict) and all(
        isinstance(k, str) and accepts(v) for k, v in cast("dict[object, object]", value).items()
    )


def _is_str_map(value: object) -> bool:
    return _is_map_of(value, _is_str)


def _is_price_table(value: object) -> bool:
    return _is_map_of(value, lambda rates: _is_map_of(rates, _is_number))


def _same(value: object) -> object:
    return value


def _as_float(value: object) -> object:
    return float(cast("float", value))


def _as_tuple(value: object) -> object:
    """A JSON list as a tuple; a single string as a 1-tuple (`projects_dirs` accepts one)."""
    return (value,) if isinstance(value, str) else tuple(cast("list[object]", value))


@dataclass(frozen=True, slots=True)
class _Check:
    field: str  # the Config field the key sets
    accepts: Callable[[object], bool]
    expected: str  # for the problem line
    convert: Callable[[object], object] = _same


_STR = "a string"
_STR_LIST = "a list of strings"
_INT = "an integer"

# config.json key -> its check. Keys not here are ignored, as are null values.
_CHECKS: dict[str, _Check] = {
    "projects_dir": _Check("projects_dir", _is_str, _STR),
    "projects_dirs": _Check("file_projects_dirs", _is_str_or_str_list, "a string or a list of strings", _as_tuple),
    "db_path": _Check("db_path", _is_str, _STR),
    "topics_dir": _Check("topics_dir", _is_str, _STR),
    "clients": _Check("clients", _is_str_list, _STR_LIST, _as_tuple),
    "default_client": _Check("default_client", _is_str, _STR),
    "project_names": _Check("project_names", _is_str_map, "an object of strings"),
    "idle_gap_minutes": _Check("idle_gap_minutes", _is_int, _INT),
    "assistant_text_cap_chars": _Check("assistant_text_cap_chars", _is_int, _INT),
    "exclude_projects": _Check("exclude_projects", _is_str_list, _STR_LIST, _as_tuple),
    "price_table": _Check("price_table", _is_price_table, "an object of objects of numbers"),
    "correction_patterns": _Check("correction_patterns", _is_str_list, _STR_LIST, _as_tuple),
    "archive_dir": _Check("archive_dir", _is_str, _STR),
    "archive_keep_days": _Check("archive_keep_days", _is_positive_int, "an integer of 1 or more"),
    "footprint_bytes_per_token": _Check(
        "footprint_bytes_per_token", _is_positive_number, "a number greater than 0", _as_float
    ),
}


@dataclass(frozen=True, slots=True, kw_only=True)
class Config:
    """Every setting, resolved from the defaults, `config.json` and the env vars, plus the file's
    projects keys as given (get_projects_dirs tells a configured value from the default by them)."""

    projects_dir: str
    db_path: str
    topics_dir: str
    clients: tuple[str, ...]
    default_client: str
    project_names: dict[str, str]  # project dir -> display name
    idle_gap_minutes: int
    assistant_text_cap_chars: int
    exclude_projects: tuple[str, ...]
    price_table: dict[str, dict[str, float]]  # model prefix -> rate name -> USD/Mtok, ints kept as given
    correction_patterns: tuple[str, ...]
    archive_dir: str
    archive_keep_days: int | None  # None keeps copies forever
    footprint_bytes_per_token: float  # A3 D7: bytes per estimated token
    file_projects_dir: str | None = None  # None when the file doesn't set it
    file_projects_dirs: tuple[str, ...] | None = None  # None when the file doesn't set it; a string is a 1-tuple

    @classmethod
    def from_json(cls, data: object, defaults: Config) -> tuple[Config, list[str]]:
        """`defaults` with the file's usable values applied, and one problem line per value ignored.

        A file that isn't a JSON object is ignored as a whole; a wrongly typed value, checked down to
        every element, is ignored as a whole."""
        if not isinstance(data, dict):
            return defaults, ["ignoring the file: expected a JSON object"]
        values: dict[str, object] = {}
        problems: list[str] = []
        for key, value in cast("dict[str, object]", data).items():
            check = _CHECKS.get(key)
            if check is None or value is None:
                continue
            if check.accepts(value):
                values[check.field] = check.convert(value)
            else:
                problems.append(f'ignoring "{key}": expected {check.expected}')
        if "projects_dir" in values:
            values["file_projects_dir"] = values["projects_dir"]
        return replace(defaults, **values), problems

    def to_json(self) -> dict[str, object]:
        """The settings as a `config.json` object, in the starter file's key order (no file_* keys)."""
        return {
            "projects_dir": self.projects_dir,
            "db_path": self.db_path,
            "topics_dir": self.topics_dir,
            "clients": list(self.clients),
            "default_client": self.default_client,
            "project_names": self.project_names,
            "idle_gap_minutes": self.idle_gap_minutes,
            "assistant_text_cap_chars": self.assistant_text_cap_chars,
            "exclude_projects": list(self.exclude_projects),
            "price_table": self.price_table,
            "correction_patterns": list(self.correction_patterns),
            "archive_dir": self.archive_dir,
            "archive_keep_days": self.archive_keep_days,
            "footprint_bytes_per_token": self.footprint_bytes_per_token,
        }
