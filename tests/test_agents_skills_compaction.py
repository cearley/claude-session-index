"""F2 (Agent/Skill/slash-command tracking, fixes B3/G3) and F3 (real compaction
detection, fixes B4) against the real-shaped fixtures."""

from session_index.parsing import scan_transcript
from tests.conftest import fixture_path, read_entries

IDLE_GAP_MINUTES = 15


def parse(session_id: str):
    return scan_transcript(read_entries(fixture_path(session_id)), IDLE_GAP_MINUTES)


# -- F2: Agent/Task tool use -> session_agents -----------------------------------


def test_agent_tool_use_recorded_with_subagent_type():
    facts = parse("agent-skill-session")
    assert facts.agents == {"code-reviewer": 1}


def test_missing_subagent_type_defaults_to_general_purpose():
    facts = parse("missing-subagent-type-session")
    assert facts.agents == {"general-purpose": 1}


# -- F2: Skill tool + slash command -> session_skills -----------------------------


def test_skill_tool_recorded_in_skills_with_source_tool():
    facts = parse("agent-skill-session")
    assert ("save-session", "tool") in facts.skills
    assert facts.skills[("save-session", "tool")] == 1


def test_slash_command_recorded_in_skills_with_source_slash():
    facts = parse("noise-session")
    assert ("/example-cmd", "slash") in facts.skills
    assert facts.skills[("/example-cmd", "slash")] == 1


# -- F3: compaction detection --------------------------------------------------


def test_compact_boundary_sets_has_compaction_and_count():
    facts = parse("compaction-session")
    assert facts.has_compaction is True
    assert facts.compaction_count == 1


def test_compact_boundary_summary_text_is_captured():
    """Topic-row shaping (session_topics, source="compaction_summary") is
    indexer.py's concern, built from facts.summaries -- see
    tests/test_baseline_parsing.py and friends for that mapping; this just
    pins that parsing.py captures the summary text itself."""
    facts = parse("compaction-session")
    assert len(facts.summaries) == 1
    assert facts.summaries[0].startswith("This session is being continued")


def test_legacy_summary_format_still_detected():
    facts = parse("legacy-summary-session")
    assert facts.has_compaction is True
    assert facts.compaction_count == 1


def test_session_without_compaction_has_zero_count():
    facts = parse("basic-session")
    assert facts.has_compaction is False
    assert facts.compaction_count == 0
