"""The shared WHERE builder (A0 step 3): `search_filters.Filters` adds whitelisted
conditions from `Filters.CONDITIONS` and keeps every value a `?` parameter.
`env_condition` passes the matched environments as one JSON array."""

import json
import re
import sqlite3

import pytest

from session_index.search_filters import PROJECT_MATCH, Filters, env_condition


def test_no_conditions_is_always_true():
    f = Filters()
    assert f.where == "1=1"
    assert f.params == []


def test_conditions_join_with_and_in_the_order_added():
    f = Filters().like("client", "acme").value("project_id", "/p")
    assert f.where == "s.client LIKE ? AND s.project_id = ?"
    assert f.params == ["%acme%", "/p"]


def test_missing_values_add_nothing():
    f = Filters().like("client", None).like("tag", "").value("project_id", None).since(None).prefix("date", None)
    assert f.where == "1=1"
    assert f.params == []


def test_zero_is_a_value():
    f = Filters().value("has_compaction", 0)
    assert f.where == "s.has_compaction = ?"
    assert f.params == [0]


def test_like_repeats_the_pattern_for_every_placeholder():
    f = Filters().like("project", "web")
    assert f.where == PROJECT_MATCH
    assert f.params == ["%web%"] * 3


def test_excluded_project_negates_the_match():
    f = Filters().like("not_project", "web")
    assert f.where == f"NOT {PROJECT_MATCH}"
    assert f.params == ["%web%"] * 3


def test_contains_escapes_like_wildcards():
    f = Filters().contains("file", "a_b%")
    assert f.params == ["%a\\_b\\%%", "%a\\_b\\%%"]
    assert "ESCAPE" in f.where


def test_prefix_matches_from_the_start():
    assert Filters().prefix("date", "2026-12").params == ["2026-12%"]


def test_automated_sessions_are_left_out_unless_included():
    assert Filters().automated(False).where == "COALESCE(s.is_automated, 0) = 0"
    assert Filters().automated(True).where == "1=1"


def test_since_filters_on_last_activity():
    f = Filters().since("2026-12-01T00:00:00")
    assert f.where == "COALESCE(s.end_time, s.start_time) >= ?"
    assert f.params == ["2026-12-01T00:00:00"]


def test_an_unknown_condition_raises():
    with pytest.raises(KeyError):
        Filters().value("s.client = 'x' OR 1", "v")


def test_copy_is_independent():
    base = Filters().like("client", "acme")
    wider = base.copy().since("2026-12-01")
    assert base.params == ["%acme%"]
    assert wider.params == ["%acme%", "2026-12-01"]


def test_every_condition_uses_only_placeholders_for_values():
    """No condition carries a literal value: each `?` is a parameter, and
    only `''` (COALESCE's empty default) and the LIKE escape are literals."""
    for name, fragment in Filters.CONDITIONS.items():
        literals = set(re.findall(r"'[^']*'", fragment))
        assert literals <= {"''", "'\\'"}, name


@pytest.fixture
def env_conn():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE sessions (session_id TEXT, source_env TEXT)")
    conn.executemany(
        "INSERT INTO sessions VALUES (?, ?)",
        [
            ("a", "/h/.claude-work/projects"),
            ("b", "/h/.claude/projects"),
            ("c", "/x/.claude-work/projects"),
        ],
    )
    yield conn
    conn.close()


def test_env_condition_passes_one_json_array(env_conn):
    sql, params = env_condition(env_conn, "work")
    assert sql == "s.source_env IN (SELECT value FROM json_each(?))"
    assert len(params) == 1
    assert sorted(json.loads(params[0])) == ["/h/.claude-work/projects", "/x/.claude-work/projects"]


def test_env_condition_selects_the_matching_sessions(env_conn):
    sql, params = env_condition(env_conn, "work")
    rows = env_conn.execute(f"SELECT session_id FROM sessions s WHERE {sql} ORDER BY 1", params).fetchall()  # noqa: S608
    assert [r[0] for r in rows] == ["a", "c"]


def test_env_condition_with_no_match_keeps_nothing(env_conn):
    sql, params = env_condition(env_conn, "nope")
    assert env_conn.execute(f"SELECT COUNT(*) FROM sessions s WHERE {sql}", params).fetchone()[0] == 0  # noqa: S608


def test_filters_env_uses_env_condition(env_conn):
    f = Filters().env(env_conn, "work")
    assert f.where == "s.source_env IN (SELECT value FROM json_each(?))"
    assert Filters().env(env_conn, None).where == "1=1"


def test_flag_adds_one_or_zero_unless_none():
    assert Filters().flag("has_compaction", True).params == [1]
    assert Filters().flag("has_compaction", False).params == [0]
    assert Filters().flag("has_compaction", None).where == "1=1"


def test_add_with_the_wrong_param_count_raises():
    with pytest.raises(ValueError, match="project.*3"):
        Filters().add("project", "%web%")


def test_conditions_cannot_be_changed_at_runtime():
    with pytest.raises(TypeError):
        Filters.CONDITIONS["evil"] = "1=1"  # pyright: ignore[reportIndexIssue]
