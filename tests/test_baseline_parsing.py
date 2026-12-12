"""Characterization tests for SessionIndexer._parse_session against real-shaped fixtures.

These guard behavior that F0-F8 must not regress: basic exchange/tool counting,
the custom-title ">>> NAME ...... [tags]" convention, and the legacy type:"summary"
compaction format (kept for old files per F3).
"""

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_basic_session_counts_exchanges_and_tools():
    data = parse("basic-session")
    # F6: exchange_count means real user turns (1 real prompt; the other two
    # "user" entries are tool-result-only). message_count keeps the raw count.
    assert data["exchange_count"] == 1
    assert data["message_count"] == 6
    assert data["tools"] == {"Read": 1, "Bash": 1}
    assert data["model"] == "claude-sonnet-5-20261001"
    assert data["start_time"] == "2026-01-15T10:00:00.000Z"
    assert data["end_time"] == "2026-01-15T10:00:15.000Z"


def test_custom_title_parses_name_and_tags():
    data = parse("custom-title-session")
    # title gets the cleaned name; title_display keeps the raw ">>> ... [tags]"
    # convention text verbatim, by design (DOMAIN.md: "latest-custom-title-wins").
    assert data["title"] == "Demo Session"
    assert data["title_display"] == ">>> Demo Session ...... [infra, tooling]"
    assert data["tags"] == "infra, tooling"


def test_legacy_summary_sets_has_compaction_and_title():
    data = parse("legacy-summary-session")
    assert data["has_compaction"] == 1
    assert data["title_display"] == "Legacy compaction summary"
    assert any(t["source"] == "compaction_summary" for t in data["topics"])
