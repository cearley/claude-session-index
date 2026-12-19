"""The format-drift canary (A5): the known list, recording observations, `sessions doctor format`, `--ack` and
the SessionEnd notice. Expected values are written out from the specs, not computed by the code under test."""

import json
from pathlib import Path

import pytest

from session_index import format_canary, format_shape, parsing
from session_index.records import FormatKind
from tests.conftest import FIXTURES_DIR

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
