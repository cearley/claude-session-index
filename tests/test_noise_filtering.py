"""F1 integration: SessionIndexer._parse_session uses session_index.text to keep
harness noise out of titles and the search index (fixes B1, B2)."""

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


def test_noise_session_title_is_the_slash_command_not_raw_wrapper_text():
    data = parse("noise-session")
    assert data["title_display"] == "/example-cmd foo bar"


def test_noise_session_fts_content_excludes_harness_noise():
    data = parse("noise-session")
    fts = data["fts_content"]
    assert "<system-reminder>" not in fts
    assert "<local-command-caveat>" not in fts
    assert "<command-name>" not in fts
    assert "Base directory for this skill" not in fts
    assert "[Request interrupted by user" not in fts


def test_noise_session_fts_content_includes_real_messages():
    data = parse("noise-session")
    fts = data["fts_content"]
    assert "error logs for yesterday" in fts
    assert "nightly job failing on Tuesdays" in fts


def test_noise_session_exchange_count_still_counts_raw_entries():
    # F6 (exchange_count accuracy) hasn't landed yet -- this still counts every
    # raw user+assistant JSONL entry, noise included. Documents today's behavior
    # so F6 has a clear before/after.
    data = parse("noise-session")
    assert data["exchange_count"] == 11
