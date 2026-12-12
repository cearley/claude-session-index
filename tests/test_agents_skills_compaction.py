"""F2 (Agent/Skill/slash-command tracking, fixes B3/G3) and F3 (real compaction
detection, fixes B4) against the real-shaped fixtures."""

from session_index.indexer import SessionIndexer
from tests.conftest import fixture_path


def parse(session_id: str) -> dict:
    idx = SessionIndexer.__new__(SessionIndexer)
    idx.project_name_map = {}
    idx.clients = []
    return idx._parse_session(fixture_path(session_id))


# -- F2: Agent/Task tool use -> session_agents -----------------------------------

def test_agent_tool_use_recorded_with_subagent_type():
    data = parse("agent-skill-session")
    assert data["agents"] == {"code-reviewer": 1}


def test_missing_subagent_type_defaults_to_general_purpose():
    data = parse("missing-subagent-type-session")
    assert data["agents"] == {"general-purpose": 1}


# -- F2: Skill tool + slash command -> session_skills -----------------------------

def test_skill_tool_recorded_in_skills_with_source_tool():
    data = parse("agent-skill-session")
    assert ("save-session", "tool") in data["skills"]
    assert data["skills"][("save-session", "tool")] == 1


def test_slash_command_recorded_in_skills_with_source_slash():
    data = parse("noise-session")
    assert ("/example-cmd", "slash") in data["skills"]
    assert data["skills"][("/example-cmd", "slash")] == 1


# -- F3: compaction detection --------------------------------------------------

def test_compact_boundary_sets_has_compaction_and_count():
    data = parse("compaction-session")
    assert data["has_compaction"] == 1
    assert data["compaction_count"] == 1


def test_compact_boundary_summary_stored_as_topic():
    data = parse("compaction-session")
    summary_topics = [t for t in data["topics"] if t["source"] == "compaction_summary"]
    assert len(summary_topics) == 1
    assert summary_topics[0]["topic"].startswith("This session is being continued")


def test_legacy_summary_format_still_detected():
    data = parse("legacy-summary-session")
    assert data["has_compaction"] == 1
    assert data["compaction_count"] == 1


def test_session_without_compaction_has_zero_count():
    data = parse("basic-session")
    assert data["has_compaction"] == 0
    assert data["compaction_count"] == 0
