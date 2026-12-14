"""Characterization tests for session_index.parsing.scan_transcript against
real-shaped fixtures.

These guard behavior that F0-F8 must not regress: basic exchange/tool counting,
the custom-title ">>> NAME ...... [tags]" convention, and the legacy type:"summary"
compaction format (kept for old files per F3).
"""

from session_index.parsing import scan_transcript
from tests.conftest import fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def parse(session_id: str):
    return scan_transcript(read_entries(fixture_path(session_id)), IDLE_GAP_MINUTES)


def test_basic_session_counts_exchanges_and_tools():
    facts = parse("basic-session")
    # F6: exchange_count means real user turns (1 real prompt; the other two
    # "user" entries are tool-result-only). message_count keeps the raw count.
    assert facts.real_user_turns == 1
    assert facts.message_count == 6
    assert facts.tools == {"Read": 1, "Bash": 1}
    assert facts.model == "claude-sonnet-5-20261001"
    assert facts.start_time == "2026-01-15T10:00:00.000Z"
    assert facts.end_time == "2026-01-15T10:00:15.000Z"


def test_custom_title_parses_name_and_tags():
    facts = parse("custom-title-session")
    # title gets the cleaned name; title_display keeps the raw ">>> ... [tags]"
    # convention text verbatim, by design (DOMAIN.md: "latest-custom-title-wins").
    assert facts.title == "Demo Session"
    assert facts.title_display == ">>> Demo Session ...... [infra, tooling]"
    assert facts.tags == "infra, tooling"


def test_legacy_summary_sets_has_compaction_and_title():
    facts = parse("legacy-summary-session")
    assert facts.has_compaction is True
    assert facts.title_display == "Legacy compaction summary"
    assert facts.summaries  # the summary text itself; topic-row shaping is indexer.py's job
