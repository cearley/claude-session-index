"""records: the checked row mapping (D2) and TextEnum (D4) of the typed-records change.

The row-mapping tests use test-local dataclasses. The column check at the end runs each covered query
(each template with every fill) on a fresh schema and checks its columns against its row record."""

import dataclasses
import json
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from session_index import analyzer, footprint, hooks_cli, records, resume, skill_inventory, sql
from session_index.indexer import SessionIndexer
from session_index.parsing import scan_transcript
from session_index.records import TextEnum, check_columns, row_as, rows_as
from session_index.search import SessionSearch
from session_index.search_filters import Filters
from tests.conftest import copy_fixture


@dataclass(frozen=True, slots=True, kw_only=True)
class Pair:
    name: str
    count: int


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    return conn


def test_row_as_builds_record_from_matching_row() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS count").fetchone()
    assert row_as(Pair, row) == Pair(name="Read", count=3)


def test_row_as_ignores_column_order() -> None:
    row = _conn().execute("SELECT 3 AS count, 'Read' AS name").fetchone()
    assert row_as(Pair, row) == Pair(name="Read", count=3)


def test_row_as_names_missing_and_extra_columns() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS total").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: missing columns ['count']; extra columns ['total']"


def test_row_as_names_only_extra_column() -> None:
    row = _conn().execute("SELECT 'Read' AS name, 3 AS count, 1 AS x").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: extra columns ['x']"


def test_row_as_rejects_duplicate_columns() -> None:
    row = _conn().execute("SELECT 'a' AS name, 'b' AS name, 3 AS count").fetchone()
    with pytest.raises(ValueError) as exc:
        row_as(Pair, row)
    assert str(exc.value) == "Pair: duplicate columns ['name']"


def test_row_as_passes_values_through_unconverted() -> None:
    row = _conn().execute("SELECT 3 AS name, '3' AS count").fetchone()
    record = row_as(Pair, row)
    assert (record.name, record.count) == (3, "3")
    assert type(record.name) is int
    assert type(record.count) is str


def test_row_as_names_only_missing_column() -> None:
    row = _conn().execute("SELECT 'Read' AS name").fetchone()
    with pytest.raises(ValueError, match="count") as exc:
        row_as(Pair, row)
    assert "extra" not in str(exc.value)


def test_rows_as_maps_a_cursor() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS count UNION ALL SELECT 'Edit', 1 ORDER BY count")
    assert rows_as(Pair, cursor) == [Pair(name="Edit", count=1), Pair(name="Read", count=3)]


def test_rows_as_checks_columns_even_with_no_rows() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS total WHERE 0")
    with pytest.raises(ValueError) as exc:
        rows_as(Pair, cursor)
    assert str(exc.value) == "Pair: missing columns ['count']; extra columns ['total']"


def test_rows_as_empty_cursor() -> None:
    cursor = _conn().execute("SELECT 'Read' AS name, 3 AS count WHERE 0")
    assert rows_as(Pair, cursor) == []


class Colour(TextEnum):
    RED = "red"
    DARK_BLUE = "dark-blue"


def test_text_enum_str_is_value() -> None:
    assert str(Colour.RED) == "red"


def test_text_enum_format_with_width_is_value() -> None:
    assert format(Colour.RED, "10s") == "red       "
    assert format(Colour.DARK_BLUE, ">10") == " dark-blue"


def test_text_enum_fstring_is_value() -> None:
    assert f"{Colour.RED}|{Colour.DARK_BLUE:12s}|" == "red|dark-blue   |"


def test_text_enum_equals_plain_string() -> None:
    assert Colour.RED == "red"
    assert Colour("dark-blue") is Colour.DARK_BLUE


def test_text_enum_json_dumps_is_value() -> None:
    assert json.dumps([Colour.RED, {"k": Colour.DARK_BLUE}]) == '["red", {"k": "dark-blue"}]'


# --- every covered query's columns match its row record (D2) -----------------

_TEMPLATE_MODULES = (footprint, hooks_cli, skill_inventory)  # its Templates register on import, for _fills

# (query text, row record name). Names, not classes, so a missing record fails only its own case.

_COVERED = [
    (sql.SearchSQL.session_header, "SessionHeader"),
    (sql.SearchSQL.topic_timeline, "TopicEntry"),
    (sql.SearchSQL.topics_compact, "TopicBrief"),
    (sql.SearchSQL.search_content, "ContentMatch"),
    (sql.SearchSQL.search_snippets, "ContentSnippet"),
    (sql.SearchSQL.search_result_session, "SearchSession"),
    (sql.SearchSQL.find_sessions, "FindSession"),
    (sql.SearchSQL.sessions_using_tool, "ToolSession"),
    (sql.SearchSQL.top_tools, "ToolTotal"),
    (sql.SearchSQL.sessions_using_skill, "SkillSession"),
    (sql.SearchSQL.top_skills, "SkillTotal"),
    (sql.SearchSQL.files_in_session, "SessionFile"),
    (sql.SearchSQL.sessions_touching_path, "FileMatch"),
    (sql.SearchSQL.first_tool_audit, "FirstToolMiss"),
    (sql.SearchSQL.memory_report, "MemoryUse"),
    (sql.SearchSQL.cost_per_model, "BucketModelUsage"),
    (sql.SearchSQL.cost, "CostRow"),
    (sql.SearchSQL.friction, "FrictionRow"),
    (sql.SearchSQL.activity, "ActivityRow"),
    (sql.AnalyzerSQL.context_session, "ContextSession"),
    (sql.AnalyzerSQL.time_per_client, "ClientTime"),
    (sql.AnalyzerSQL.overview, "Overview"),
    (sql.AnalyzerSQL.top_tools, "ToolTotal"),
    (sql.AnalyzerSQL.top_topics, "TopicCount"),
    (sql.AnalyzerSQL.by_project, "ProjectTime"),
    (sql.AnalyzerSQL.daily_trend, "DayTrend"),
    (sql.AnalyzerSQL.tool_trends, "ToolTrend"),
    (sql.AnalyzerSQL.by_env, "EnvTime"),
    (sql.AnalyzerSQL.by_model, "ModelTokens"),
    (sql.AnalyzerSQL.by_skill, "SkillUse"),
    (sql.AnalyzerSQL.by_mcp_server, "McpServerUse"),
    (sql.ArchiveSQL.file_row, "ArchiveFile"),
    (sql.ArchiveSQL.rebuild_candidates, "RebuildCandidate"),
    (sql.ArchiveSQL.indexed_archived_transcripts, "ArchivedTranscript"),
    (sql.ArchiveSQL.unindexed_archived_transcripts, "ArchivedTranscript"),
    (sql.ArchiveSQL.status_files, "StatusFile"),
    (sql.ArchiveSQL.status_files_unarchived, "StatusFile"),
    (sql.ArchiveSQL.all_files, "ArchiveFile"),
    (sql.ArchiveSQL.prune_candidates, "PruneCandidate"),
    (sql.ArchiveSQL.session_files, "ArchiveFile"),
    (sql.FormatSQL.observations, "ObservationRow"),
    (sql.SubagentSQL.stored_children, "StoredChild"),
    (sql.SubagentSQL.children_of, "ChildRow"),
    (sql.FormatSQL.coverage, "FormatCoverage"),
    (sql.FootprintSQL.turns_of, "TurnRow"),
    (sql.FootprintSQL.pieces_of, "PieceRow"),
    (sql.FootprintSQL.by_group, "FootprintTotal"),
    (sql.PostmortemSQL.session, "PostmortemSession"),
    (sql.PostmortemSQL.events, "EventRow"),
    (sql.PostmortemSQL.hook_counts, "HookCount"),
    (sql.PostmortemSQL.hook_problems, "HookProblem"),
    (sql.PostmortemSQL.hits, "HitRow"),
    (sql.PostmortemSQL.child_counts, "ChildCounts"),
    (sql.SkillInventorySQL.used, "UsedSkill"),
    (sql.SkillInventorySQL.used_in, "SkillPlace"),
    (sql.HookSQL.by_name, "HookTotal"),
    (sql.HookSQL.by_session, "HookSession"),
    (sql.HookSQL.failing_commands, "FailingCommand"),
    (sql.HookSQL.blocking_commands, "BlockingCommand"),
]


@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sqlite3.Connection]:
    tmp: Path = tmp_path_factory.mktemp("record_columns")
    (tmp / "projects").mkdir()
    idx = SessionIndexer(db_path=tmp / "s.db", projects_dirs=[tmp / "projects"])
    idx.connect()
    yield idx.conn
    idx.close()


def _placeholders(text: str) -> int:
    code = re.sub(r"'[^']*'", "", re.sub(r"(?m)^\s*--[^\n]*", "", text))
    return code.count("?")


def _fills(query: str) -> Iterator[str]:
    """The query itself, or for a template every fill: each whitelisted choice, with `{where}` as each
    Filters condition (as in test_sql_slots.py)."""
    if not sql.slot_names(query):
        yield query
        return
    (template,) = [t for t in sql.Template.registry if t.query == query]
    for parts in template.variants():
        has_where = "where" in sql.slot_names(query)
        for where in ["1=1", *Filters.CONDITIONS.values()] if has_where else [None]:
            yield sql.fill(query, dict(parts) if where is None else {**parts, "where": where})


@pytest.mark.parametrize(("query", "record"), _COVERED, ids=[name for _, name in _COVERED])
def test_query_columns_match_row_record(fresh_db: sqlite3.Connection, query: str, record: str) -> None:
    cls = getattr(records, record)
    checked = 0
    for text in _fills(query):
        cursor = fresh_db.execute(text, [0] * _placeholders(text))  # 0: LIMIT rejects NULL
        check_columns(cls, [d[0] for d in cursor.description])
        checked += 1
    assert checked


# --- query methods return their records (D3, D7) ------------------------------


@pytest.fixture
def skill_searcher(indexer: SessionIndexer, project_dir: Path) -> SessionSearch:
    indexer.index_session(file_path=str(copy_fixture("agent-skill-session", project_dir)))
    searcher = SessionSearch(db_path=indexer.db_path)
    searcher.conn = indexer.conn
    return searcher


def test_tools_split_into_totals_and_sessions(skill_searcher: SessionSearch) -> None:
    assert set(skill_searcher.top_tools()) == {
        records.ToolTotal(tool_name="Agent", total=1, session_count=1),
        records.ToolTotal(tool_name="Skill", total=1, session_count=1),
    }
    (hit,) = skill_searcher.sessions_using_tool("Skil")
    assert (type(hit), hit.session_id, hit.tool_name, hit.use_count) == (
        records.ToolSession,
        "agent-skill-session",
        "Skill",
        1,
    )


def test_skills_split_into_totals_and_sessions(skill_searcher: SessionSearch) -> None:
    assert skill_searcher.top_skills() == [
        records.SkillTotal(skill_name="save-session", source="tool", total=1, session_count=1)
    ]
    (hit,) = skill_searcher.sessions_using_skill("save")
    assert (type(hit), hit.skill_name, hit.source, hit.use_count) == (records.SkillSession, "save-session", "tool", 1)


def test_stats_is_a_db_stats_record(skill_searcher: SessionSearch) -> None:
    stats = skill_searcher.stats()
    assert isinstance(stats, records.DbStats)
    assert (stats.total_sessions, stats.total_tools, stats.total_agents) == (1, 2, 1)
    assert stats.top_tools == {"Agent": 1, "Skill": 1}
    assert stats.date_range == records.DateRange(earliest="2026-03-01", latest="2026-03-01")


def test_db_stats_to_json_keeps_the_old_keys_in_order(skill_searcher: SessionSearch) -> None:
    stats = skill_searcher.stats()
    assert isinstance(stats, records.DbStats)
    out = stats.to_json()
    assert list(out) == [
        "total_sessions",
        "total_topics",
        "total_tools",
        "total_agents",
        "by_project",
        "by_client",
        "top_tools",
        "sessions_with_topics",
        "date_range",
    ]
    assert out["date_range"] == {"earliest": "2026-03-01", "latest": "2026-03-01"}


def test_find_wraps_the_row_with_its_topics(skill_searcher: SessionSearch) -> None:
    (found,) = skill_searcher.find(include_automated=True)
    assert isinstance(found, records.FoundSession)
    assert isinstance(found.session, records.FindSession)
    assert found.session.session_id == "agent-skill-session"
    assert isinstance(found.topics, tuple)


def test_search_hit_carries_snippet_role_and_topics(indexer: SessionIndexer, skill_searcher: SessionSearch) -> None:
    indexer.add_topic("agent-skill-session", "audit the module", "hook")
    (hit,) = skill_searcher.search("checkpoint", include_automated=True)
    assert isinstance(hit.session, records.SearchSession)
    assert hit.session.session_id == "agent-skill-session"
    assert (
        hit.snippet
        == "Dispatching a review agent.\nNow saving a >>>checkpoint<<<.\nAudit complete and >>>checkpoint<<< saved."
    )
    assert hit.matched_in == "assistant"
    assert hit.topics == (records.TopicBrief(topic="audit the module", source="hook"),)


def test_activity_to_json_writes_the_selected_dims_in_order_then_the_fixed_columns() -> None:
    row = records.ActivityRow(
        day="2026-03-01",
        project="demo",
        active_minutes=5,
        session_count=1,
        clients="Personal",
        projects="demo",
        session_ids="s1",
        titles="t",
    )
    fixed = ["active_minutes", "session_count", "clients", "projects", "session_ids", "titles"]
    assert list(row.to_json((records.ActivityDim.PROJECT, records.ActivityDim.DAY))) == ["project", "day", *fixed]
    assert row.to_json((records.ActivityDim.DAY,)) == {
        "day": "2026-03-01",
        "active_minutes": 5,
        "session_count": 1,
        "clients": "Personal",
        "projects": "demo",
        "session_ids": "s1",
        "titles": "t",
    }


def test_activity_dims_and_formats_keep_the_cli_order() -> None:
    assert [d.value for d in records.ActivityDim] == ["day", "project"]
    assert [f.value for f in records.ActivityFormat] == ["table", "csv", "json", "md", "freshbooks"]


# --- analyzer.py's results (D3, D7) -------------------------------------------


@pytest.fixture
def context_db(indexer: SessionIndexer, project_dir: Path) -> Path:
    indexer.index_session(file_path=str(copy_fixture("compaction-session", project_dir)))
    return indexer.db_path


def test_analytics_is_an_analytics_record(skill_searcher: SessionSearch) -> None:
    result = analyzer.analytics(db_path=skill_searcher.db_path, include_automated=True)
    assert isinstance(result, records.Analytics)
    assert isinstance(result.overview, records.Overview)
    assert result.overview.total_sessions == 1
    assert result.by_skill == (records.SkillUse(skill_name="save-session", uses=1, sessions=1),)
    (by_model,) = result.by_model
    assert isinstance(by_model.row, records.ModelTokens)
    assert (by_model.estimated_cost, by_model.unpriced_models) == (None, None)
    assert (result.estimated_cost, result.unpriced_models) == (None, None)


def test_analytics_with_a_price_table_carries_costs(skill_searcher: SessionSearch) -> None:
    result = analyzer.analytics(db_path=skill_searcher.db_path, include_automated=True, price_table={"x": {}})
    (by_model,) = result.by_model
    assert by_model.estimated_cost is None
    assert by_model.unpriced_models == (by_model.row.model,)
    assert result.estimated_cost == 0.0
    assert result.unpriced_models == (by_model.row.model,)


def test_get_context_is_a_tagged_context(context_db: Path) -> None:
    result = analyzer.get_context("compaction", db_path=context_db)
    assert result.kind == "context"
    assert isinstance(result, records.Context)
    assert isinstance(result.session, records.ContextSession)
    assert result.session.session_id == "compaction-session"
    assert result.total_matches == len(result.exchanges) == 3
    assert all(isinstance(ex, records.Exchange) for ex in result.exchanges)


def test_get_context_for_an_unknown_session_is_a_tagged_error(context_db: Path) -> None:
    result = analyzer.get_context("zzznotasession", db_path=context_db)
    assert result == records.ContextError(error="Session not found: zzznotasession")
    assert result.kind == "error"


def test_extract_exchanges_returns_exchange_records(project_dir: Path) -> None:
    exchanges = analyzer.extract_exchanges(copy_fixture("compaction-session", project_dir), query="rate limiting")
    assert isinstance(exchanges, tuple)
    assert exchanges[0] == records.Exchange(
        user="Great, now also add rate limiting.",
        assistant="Added rate limiting to the login endpoint.",
        timestamp=exchanges[0].timestamp,
    )


def test_last_messages_is_a_record(project_dir: Path) -> None:
    result = resume.last_messages(copy_fixture("compaction-session", project_dir), n_user=1)
    assert result == records.LastMessages(
        user_prompts=("Great, now also add rate limiting.",),
        last_assistant="Added rate limiting to the login endpoint.",
    )


# Every record built through row_as/rows_as in the package is one the column check covers.
_ROW_MAPPED = re.compile(r"\brows?_as\(\s*(?:records\.)?(\w+)")


def test_every_row_mapped_record_is_column_checked() -> None:
    pkg = Path(sql.__file__).parent.parent
    used = {m for path in pkg.rglob("*.py") for m in _ROW_MAPPED.findall(path.read_text())}
    used -= {"cls"}  # the records package's own definitions
    assert used
    assert used <= {name for _, name in _COVERED}


# --- parsing.py's TranscriptFacts (D8) ----------------------------------------


def test_event_kinds_are_the_ten_in_docs_order() -> None:
    assert issubclass(records.EventKind, TextEnum)
    assert [k.value for k in records.EventKind] == [
        "tool",
        "agent",
        "skill",
        "user",
        "slash",
        "interrupt",
        "error",
        "compact",
        "hook_block",
        "denied",
    ]


def test_transcript_facts_is_frozen_and_holds_tuples_of_records() -> None:
    entries = [
        {"type": "user", "timestamp": "2026-05-01T10:00:00.000Z", "message": {"content": "Please read the file"}},
        {
            "type": "assistant",
            "timestamp": "2026-05-01T10:00:05.000Z",
            "message": {
                "id": "m1",
                "model": "claude-sonnet-5-20261001",
                "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "/a.py"}}],
            },
        },
    ]
    facts = scan_transcript(entries, idle_gap_minutes=15)
    assert isinstance(facts, records.TranscriptFacts)
    for name in ("user_prompts", "assistant_texts", "summaries", "models", "files", "events"):
        assert isinstance(getattr(facts, name), tuple), name
    assert all(isinstance(m, records.ModelUsage) for m in facts.models)
    assert all(isinstance(f, records.FileTouch) for f in facts.files)
    assert all(isinstance(e, records.Event) for e in facts.events)
    assert [e.kind for e in facts.events] == [records.EventKind.USER, records.EventKind.TOOL]
    assert all(type(e.kind) is records.EventKind for e in facts.events)
    with pytest.raises(dataclasses.FrozenInstanceError):
        facts.model = "x"  # type: ignore[misc]
