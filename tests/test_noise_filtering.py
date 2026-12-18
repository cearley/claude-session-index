"""F1 integration: session_index.parsing uses session_index.text to keep
harness noise out of titles and user_prompts (fixes B1, B2). Building the FTS
string itself (joining/truncating user_prompts) is indexer.py's job, not
parsing.py's -- these tests check facts.user_prompts directly."""

from session_index.parsing import scan_transcript
from tests.conftest import fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def parse(session_id: str):
    return scan_transcript(read_entries(fixture_path(session_id)), IDLE_GAP_MINUTES)


def test_noise_session_title_is_the_slash_command_not_raw_wrapper_text():
    facts = parse("noise-session")
    assert facts.title_display == "/example-cmd foo bar"


def test_noise_session_user_prompts_exclude_harness_noise():
    facts = parse("noise-session")
    joined = "\n".join(facts.user_prompts)
    assert "<system-reminder>" not in joined
    assert "<local-command-caveat>" not in joined
    assert "<command-name>" not in joined
    assert "Base directory for this skill" not in joined
    assert "[Request interrupted by user" not in joined


def test_noise_session_user_prompts_include_real_messages():
    facts = parse("noise-session")
    joined = "\n".join(facts.user_prompts)
    assert "error logs for yesterday" in joined
    assert "nightly job failing on Tuesdays" in joined


def test_noise_session_exchange_count_means_real_turns_not_raw_entries():
    # F6: exchange_count now means real user turns (user text entries after F1
    # cleaning), not every raw JSONL entry. See tests/test_model_accuracy.py for
    # the full before/after; message_count keeps the old raw count.
    facts = parse("noise-session")
    assert facts.real_user_turns == 3
    assert facts.message_count == 11
