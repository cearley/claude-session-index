"""The format-drift canary (A5): the known-value list, and (from later groups) recording observations, the
`sessions doctor format` report, acknowledgements and the SessionEnd notice."""

from __future__ import annotations

from functools import cache
from pathlib import Path

try:
    from .records import FormatKind
except ImportError:
    from records import FormatKind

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
