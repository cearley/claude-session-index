"""Session accounting fixes (OpenSpec change fix-session-accounting): one
automated-session rule on search, files and resume; analytics reports active
time alongside wall-clock; the analytics trend sections honor filters; cost,
friction, activity and analytics group projects by identity; --env and
_env_label coverage."""

import json
import sys
from datetime import datetime, timedelta, timezone

import pytest

from session_index import cli
from session_index.analyzer import analytics, format_analytics
from session_index.indexer import SessionIndexer, resolve_project_identity
from session_index.search import SessionSearch

NOW = datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def write_session(
    project_dir, session_id, start, *, cwd="/Users/testuser/work/demo-project", word="zebracorn", tools=()
):
    """A two-prompt session (not near-empty) starting at `start` (UTC). Its
    entries are at +0, +1, +60 and +62 minutes, so with the default 15-minute
    idle cutoff it has 3 active minutes and 62 wall-clock minutes. `tools` is
    a list of (name, input) tool calls made in the first reply."""
    base = {"cwd": cwd, "sessionId": session_id, "version": "2.1.100", "gitBranch": "main", "entrypoint": "cli"}
    usage = {"input_tokens": 100, "output_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    blocks = [{"type": "tool_use", "id": f"t{i}", "name": n, "input": inp} for i, (n, inp) in enumerate(tools)]
    entries = [
        {**base, "type": "user", "timestamp": _ts(start), "uuid": "u1",
         "message": {"role": "user", "content": f"First prompt about {word}."}},
        {**base, "type": "assistant", "timestamp": _ts(start + timedelta(minutes=1)), "uuid": "a1",
         "message": {"id": f"m-{session_id}-1", "role": "assistant", "model": "claude-test",
                     "content": [{"type": "text", "text": "A reply."}, *blocks], "usage": usage}},
        {**base, "type": "user", "timestamp": _ts(start + timedelta(minutes=60)), "uuid": "u2",
         "message": {"role": "user", "content": "Second prompt, after a long break."}},
        {**base, "type": "assistant", "timestamp": _ts(start + timedelta(minutes=62)), "uuid": "a2",
         "message": {"id": f"m-{session_id}-2", "role": "assistant", "model": "claude-test",
                     "content": [{"type": "text", "text": "Another reply."}], "usage": usage}},
    ]  # fmt: skip
    path = project_dir / f"{session_id}.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return path


def run(monkeypatch, db_path, args):
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db_path), *args])
    cli.main()


def searcher_for(indexer) -> SessionSearch:
    s = SessionSearch(db_path=indexer.db_path)
    s.conn = indexer.conn
    return s


@pytest.fixture(autouse=True)
def no_real_transcripts(tmp_path, monkeypatch):
    """An empty DB triggers the first-run backfill; keep it off the real
    ~/.claude*/projects by pointing the default projects dirs at nothing."""
    empty = tmp_path / "no-projects"
    empty.mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(empty))


READ_ZEBRA = [("Read", {"file_path": "/Users/testuser/work/demo-project/zebra.py"})]


@pytest.fixture
def mixed(indexer, project_dir):
    """One normal and one automated (scratch /tmp cwd) session, both
    mentioning `zebracorn` and both reading zebra.py."""
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "normal-sess", start, tools=READ_ZEBRA)))
    indexer.index_session(
        file_path=str(write_session(project_dir, "scratch-sess", start, cwd="/tmp/scratch", tools=READ_ZEBRA))
    )
    return indexer


# -- A. one automated-session rule: search, files, resume ----------------------


def test_search_hides_automated_sessions_by_default(mixed):
    assert [r["session_id"] for r in searcher_for(mixed).search("zebracorn")] == ["normal-sess"]


def test_search_include_automated_brings_them_back(mixed):
    ids = {r["session_id"] for r in searcher_for(mixed).search("zebracorn", include_automated=True)}
    assert ids == {"normal-sess", "scratch-sess"}


def test_cli_search_include_automated(mixed, monkeypatch, capsys):
    run(monkeypatch, mixed.db_path, ["search", "zebracorn"])
    out = capsys.readouterr().out
    assert "1 results" in out and "scratch-" not in out
    run(monkeypatch, mixed.db_path, ["search", "zebracorn", "--include-automated"])
    assert "2 results" in capsys.readouterr().out


def test_bare_text_search_accepts_include_automated(mixed, monkeypatch, capsys):
    monkeypatch.setattr(cli.config, "get_db_path", lambda *a, **k: mixed.db_path)
    monkeypatch.setattr(sys, "argv", ["sessions", "zebracorn", "--include-automated"])
    cli.main()
    assert "2 results" in capsys.readouterr().out


def test_files_hides_automated_sessions_by_default(mixed):
    assert [r["session_id"] for r in searcher_for(mixed).files_usage(path_substring="zebra.py")] == ["normal-sess"]


def test_files_include_automated_brings_them_back(mixed):
    rows = searcher_for(mixed).files_usage(path_substring="zebra.py", include_automated=True)
    assert {r["session_id"] for r in rows} == {"normal-sess", "scratch-sess"}


def test_cli_files_include_automated(mixed, monkeypatch, capsys):
    run(monkeypatch, mixed.db_path, ["files", "zebra.py"])
    out = capsys.readouterr().out
    assert "1 matches" in out and "scratch-" not in out
    run(monkeypatch, mixed.db_path, ["files", "zebra.py", "--include-automated"])
    assert "2 matches" in capsys.readouterr().out


def test_files_session_lists_an_automated_session_by_id(mixed, monkeypatch, capsys):
    """Naming one session with --session is explicit, so it isn't filtered."""
    run(monkeypatch, mixed.db_path, ["files", "--session", "scratch-sess"])
    assert "zebra.py" in capsys.readouterr().out


def test_resume_hides_automated_sessions_by_default(indexer, project_dir, monkeypatch, capsys):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "scratch-sess", start, cwd="/tmp/scratch")))
    run(monkeypatch, indexer.db_path, ["resume", "--project", "demo"])
    assert capsys.readouterr().out == "No matching sessions.\n"


def test_resume_include_automated_brings_them_back(indexer, project_dir, monkeypatch, capsys):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "scratch-sess", start, cwd="/tmp/scratch")))
    run(monkeypatch, indexer.db_path, ["resume", "--project", "demo", "--include-automated"])
    assert "claude --resume scratch-sess" in capsys.readouterr().out


# -- B. analytics: active time first, wall-clock alongside ---------------------


@pytest.fixture
def recent_pair(indexer, project_dir):
    """Two normal sessions started 2 days ago: 3 active / 62 wall-clock
    minutes each."""
    start = (NOW - timedelta(days=2)).replace(microsecond=0)
    for sid in ("acct-a", "acct-b"):
        indexer.index_session(file_path=str(write_session(project_dir, sid, start)))
    return indexer


def test_fixture_session_has_3_active_and_62_wall_clock_minutes(recent_pair):
    row = recent_pair.conn.execute(
        "SELECT active_minutes, duration_minutes FROM sessions WHERE session_id='acct-a'"
    ).fetchone()
    assert (row["active_minutes"], row["duration_minutes"]) == (3, 62)


def test_analytics_sums_active_minutes_alongside_wall_clock(recent_pair):
    r = analytics(db_path=recent_pair.db_path)
    assert r["overview"]["total_active_minutes"] == 6
    assert r["overview"]["avg_active_minutes"] == 3.0
    assert r["overview"]["total_minutes"] == 124
    assert [(x["active_minutes"], x["total_minutes"]) for x in r["time_per_client"]] == [(6, 124)]
    assert [(x["active_minutes"], x["total_minutes"]) for x in r["by_project"]] == [(6, 124)]
    assert [(x["active_minutes"], x["total_minutes"]) for x in r["by_env"]] == [(6, 124)]
    assert [(x["active_minutes"], x["minutes"]) for x in r["daily_trend"]] == [(6, 124)]


def test_analytics_treats_missing_active_minutes_as_zero(recent_pair):
    recent_pair.conn.execute("UPDATE sessions SET active_minutes = NULL WHERE session_id='acct-b'")
    recent_pair.conn.commit()
    r = analytics(db_path=recent_pair.db_path)
    assert r["overview"]["total_active_minutes"] == 3
    assert r["overview"]["avg_active_minutes"] == 1.5


def test_format_analytics_leads_with_active_time(recent_pair):
    out = format_analytics(analytics(db_path=recent_pair.db_path))
    assert "📊 2 sessions · 0.1h active (2.1h wall-clock) · avg 3.0min active/session · avg 2.0 exchanges" in out
    assert "Personal                      2 sessions     0.1h active (2.1h wall-clock)  avg 2.0 exchanges" in out
    assert "     2 sessions     0.1h active (2.1h wall-clock)\n" in out
    assert "  2 sessions    0.1h active (2.1h wall-clock)" in out  # daily trend


def test_format_analytics_empty_period(indexer, monkeypatch, capsys):
    run(monkeypatch, indexer.db_path, ["analytics", "--week"])
    out = capsys.readouterr().out
    assert "📊 0 sessions · 0h active (0h wall-clock) · avg 0min active/session · avg 0 exchanges" in out


# -- C. trend sections honor filters -------------------------------------------


@pytest.fixture
def trend_db(indexer, projects_root):
    """Recent sessions in two projects plus an automated one, each calling a
    tool of its own: alpha -> AlphaTool, beta -> BetaTool, /tmp -> ScratchTool."""
    start = (NOW - timedelta(days=2)).replace(microsecond=0)
    for name, cwd, tool in (
        ("alpha", "/Users/testuser/work/alpha", "AlphaTool"),
        ("beta", "/Users/testuser/work/beta", "BetaTool"),
        ("scratch", "/tmp/scratch", "ScratchTool"),
    ):
        d = projects_root / f"-Users-testuser-work-{name}"
        d.mkdir()
        path = write_session(d, f"{name}-sess", start, cwd=cwd, tools=[(tool, {})])
        indexer.index_session(file_path=str(path))
    return indexer


def _trend_tools(result):
    return {r["tool_name"] for r in result["tool_trends"]}


def _trend_sessions(result):
    return sum(r["sessions"] for r in result["daily_trend"])


def test_trends_leave_out_automated_sessions_by_default(trend_db):
    r = analytics(db_path=trend_db.db_path)
    assert _trend_sessions(r) == 2
    assert _trend_tools(r) == {"AlphaTool", "BetaTool"}


def test_trends_include_automated_sessions_on_request(trend_db):
    r = analytics(db_path=trend_db.db_path, include_automated=True)
    assert _trend_sessions(r) == 3
    assert "ScratchTool" in _trend_tools(r)


def test_trends_honor_project_filter(trend_db):
    r = analytics(db_path=trend_db.db_path, project="alpha")
    assert _trend_sessions(r) == 1
    assert _trend_tools(r) == {"AlphaTool"}


def test_trends_honor_client_and_env_filters(trend_db):
    r = analytics(db_path=trend_db.db_path, client="NoSuchClient")
    assert (_trend_sessions(r), _trend_tools(r)) == (0, set())
    r = analytics(db_path=trend_db.db_path, env="no-such-env")
    assert (_trend_sessions(r), _trend_tools(r)) == (0, set())


def test_trends_keep_their_own_window_under_a_period_flag(trend_db):
    """--week limits the other sections; the trends keep 14 days / this week
    vs last week (a session 10 days old shows only in the trends)."""
    d = trend_db.projects_dirs[0] / "-Users-testuser-work-alpha"
    old = (NOW - timedelta(days=10)).replace(microsecond=0)
    trend_db.index_session(file_path=str(write_session(d, "alpha-old", old, cwd="/Users/testuser/work/alpha")))
    r = analytics(db_path=trend_db.db_path, week=True)
    assert r["overview"]["total_sessions"] == 2
    assert _trend_sessions(r) == 3


def test_tool_trends_count_a_session_by_last_activity(indexer, project_dir):
    """Started 10 days ago, last active 2 days ago: its tool use counts as
    this week, not last week."""
    start = (NOW - timedelta(days=10)).replace(microsecond=0)
    path = write_session(project_dir, "long-sess", start, tools=[("LongTool", {})])
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    late = {**entries[2], "timestamp": _ts(NOW - timedelta(days=2)), "uuid": "u3"}
    path.write_text("".join(json.dumps(e) + "\n" for e in [*entries, late]))
    indexer.index_session(file_path=str(path))

    trends = {r["tool_name"]: r for r in analytics(db_path=indexer.db_path)["tool_trends"]}
    assert (trends["LongTool"]["this_week"], trends["LongTool"]["last_week"]) == (1, 0)


# -- D. group by project identity ----------------------------------------------


TT_ID = "/users/testuser/work/time-tracking"


def _index_in(indexer, projects_root, sid, folder, cwd, start=datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)):
    d = projects_root / folder
    d.mkdir(exist_ok=True)
    indexer.index_session(file_path=str(write_session(d, sid, start, cwd=cwd)))


@pytest.fixture
def same_project(indexer, projects_root):
    """Two sessions from differently named project folders whose cwds differ
    only in case, so both resolve to project_id TT_ID."""
    _index_in(
        indexer, projects_root, "tt-a", "-Users-testuser-work-Time-Tracking", "/Users/testuser/work/Time-Tracking"
    )
    _index_in(
        indexer, projects_root, "tt-b", "-Users-testuser-work-time-tracking", "/Users/testuser/work/time-tracking"
    )
    rows = indexer.conn.execute("SELECT project_id, project_name FROM sessions ORDER BY session_id").fetchall()
    assert {r["project_id"] for r in rows} == {TT_ID}
    assert rows[0]["project_name"] != rows[1]["project_name"]
    name = indexer.conn.execute("SELECT name FROM projects WHERE project_id=?", (TT_ID,)).fetchone()["name"]
    return indexer, name


def test_cost_by_project_groups_by_project_identity(same_project):
    idx, name = same_project
    rows = searcher_for(idx).cost(by="project")
    assert [(r["project"], r["session_count"]) for r in rows] == [(name, 2)]


def test_cost_by_project_prices_the_identity_bucket(indexer, projects_root):
    """The label (a project_names override) differs from the grouping key
    (the full-path id), so pricing must match rows on the key."""
    indexer.project_name_map = {TT_ID: "Timesheets"}
    _index_in(
        indexer, projects_root, "tt-a", "-Users-testuser-work-Time-Tracking", "/Users/testuser/work/Time-Tracking"
    )
    _index_in(
        indexer, projects_root, "tt-b", "-Users-testuser-work-time-tracking", "/Users/testuser/work/time-tracking"
    )
    rows = searcher_for(indexer).cost(by="project", price_table={"claude-test": {"input": 1.0, "output": 1.0}})
    assert [(r["project"], r["estimated_cost"]) for r in rows] == [("Timesheets", pytest.approx(440 / 1_000_000))]
    assert "_key" not in rows[0]


def test_friction_by_project_groups_by_project_identity(same_project):
    idx, name = same_project
    rows = searcher_for(idx).friction(by="project")
    assert [(r["project"], r["session_count"]) for r in rows] == [(name, 2)]


def test_activity_by_project_groups_by_project_identity(same_project):
    idx, name = same_project
    rows = searcher_for(idx).activity(by="project")
    assert [(r["project"], r["session_count"]) for r in rows] == [(name, 2)]


def test_analytics_by_project_groups_by_project_identity(same_project):
    idx, name = same_project
    rows = analytics(db_path=idx.db_path)["by_project"]
    assert [(r["project_name"], r["sessions"]) for r in rows] == [(name, 2)]


def test_cli_cost_by_project_shows_the_project_name(same_project, monkeypatch, capsys):
    idx, name = same_project
    run(monkeypatch, idx.db_path, ["cost", "--by", "project"])
    lines = [ln for ln in capsys.readouterr().out.splitlines()[1:] if ln.strip()]
    assert len(lines) == 1 and lines[0].strip().startswith(name)


def test_project_label_falls_back_to_project_name_without_identity(indexer, project_dir):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "legacy-sess", start)))
    indexer.conn.execute("UPDATE sessions SET project_id = NULL")
    indexer.conn.commit()
    legacy = indexer.conn.execute("SELECT project_name FROM sessions").fetchone()["project_name"]
    assert [r["project"] for r in searcher_for(indexer).cost(by="project")] == [legacy]


@pytest.fixture
def two_apis(indexer, projects_root):
    """Two unrelated repos that are both named `api`."""
    _index_in(indexer, projects_root, "api-a", "-x-clientA-api", "/x/clientA/api")
    _index_in(indexer, projects_root, "api-b", "-x-clientB-api", "/x/clientB/api")
    return indexer


def test_same_folder_name_under_different_parents_stays_two_projects(two_apis):
    ids = {r["project_id"] for r in two_apis.conn.execute("SELECT project_id FROM sessions")}
    assert ids == {"/x/clienta/api", "/x/clientb/api"}
    s = searcher_for(two_apis)
    assert [(r["project"], r["session_count"]) for r in s.cost(by="project")] == [("api", 1), ("api", 1)]
    assert [(r["project"], r["session_count"]) for r in s.activity(by="project")] == [("api", 1), ("api", 1)]
    by_project = analytics(db_path=two_apis.db_path)["by_project"]
    assert [(r["project_name"], r["sessions"]) for r in by_project] == [("api", 1), ("api", 1)]


def test_project_label_is_the_ids_last_segment_when_projects_row_is_missing(two_apis):
    two_apis.conn.execute("DELETE FROM projects")
    two_apis.conn.commit()
    """Missing projects row: the label is the id's last path segment, not a
    full path that would end up in exports."""
    labels = sorted(r["project"] for r in searcher_for(two_apis).cost(by="project"))
    assert labels == ["api", "api"]


def test_project_filter_matches_the_project_name_label(indexer, projects_root, monkeypatch, capsys):
    """A label copied from a report works as --project input."""
    indexer.project_name_map = {"/x/clienta/api": "Acme API"}
    _index_in(indexer, projects_root, "api-a", "-x-clientA-api", "/x/clientA/api")
    _index_in(indexer, projects_root, "api-b", "-x-clientB-api", "/x/clientB/api")
    s = searcher_for(indexer)
    assert [r["session_id"] for r in s.find(project="Acme API")] == ["api-a"]
    assert [r["session_id"] for r in s.find(exclude_project="Acme API")] == ["api-b"]
    assert [r["session_ids"] for r in s.activity(by="project", project="Acme API")] == ["api-a"]
    assert analytics(db_path=indexer.db_path, project="Acme API")["overview"]["total_sessions"] == 1
    assert [r["session_id"] for r in s.first_tool_audit("NoSuchTool", project="Acme API")] == []
    run(monkeypatch, indexer.db_path, ["resume", "--project", "Acme API"])
    assert "claude --resume api-a" in capsys.readouterr().out


def test_activity_projects_column_carries_the_label(indexer, projects_root):
    indexer.project_name_map = {"/x/clienta/api": "Acme API"}
    _index_in(indexer, projects_root, "api-a", "-x-clientA-api", "/x/clientA/api")
    assert [r["projects"] for r in searcher_for(indexer).activity(by="day")] == ["Acme API"]


def test_daily_trend_counts_a_session_started_before_the_window_but_active_in_it(indexer, project_dir):
    start = (NOW - timedelta(days=20)).replace(microsecond=0)
    path = write_session(project_dir, "old-start", start, tools=[("LateTool", {})])
    entries = [json.loads(line) for line in path.read_text().splitlines()]
    late = {**entries[2], "timestamp": _ts(NOW - timedelta(days=2)), "uuid": "u3"}
    path.write_text("".join(json.dumps(e) + "\n" for e in [*entries, late]))
    indexer.index_session(file_path=str(path))

    r = analytics(db_path=indexer.db_path, week=True)
    assert r["overview"]["total_sessions"] == 1
    assert [(d["day"], d["sessions"]) for d in r["daily_trend"]] == [(start.strftime("%Y-%m-%d"), 1)]
    assert [(t["tool_name"], t["this_week"], t["last_week"]) for t in r["tool_trends"]] == [("LateTool", 1, 0)]


def test_format_analytics_tolerates_rows_without_active_minutes():
    data = {
        "overview": {"total_sessions": 1},
        "by_project": [{"project_name": "x", "sessions": 1, "total_minutes": 60}],
    }
    assert "0.0h active (1.0h wall-clock)" in format_analytics(data)


# -- F. project identity is the full git-root (or cwd) path --------------------


def test_project_id_is_the_lowercased_full_git_root_path(tmp_path):
    repo = tmp_path / "Client-A" / "api"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    assert resolve_project_identity(str(repo / "src")) == (str(repo).lower(), "api")


def test_project_id_is_the_lowercased_cwd_without_a_git_root():
    assert resolve_project_identity("/Users/TestUser/work/Demo-Project") == (
        "/users/testuser/work/demo-project",
        "Demo Project",
    )


@pytest.mark.parametrize(
    "key", ["-Users-testuser-work-demo-project", "/users/testuser/work/demo-project", "demo project"]
)
def test_project_names_override_accepts_dir_name_full_id_and_old_short_key(indexer, project_dir, key):
    indexer.project_name_map = {key: "Demo!"}
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "named", start)))
    row = indexer.conn.execute("SELECT name FROM projects").fetchone()
    assert row["name"] == "Demo!"


def test_old_short_ids_are_replaced_and_their_projects_rows_pruned_on_the_next_pass(indexer, project_dir):
    """A DB indexed before full-path ids: short project_id, older
    parser_version, a projects row keyed by the short id. The next
    incremental pass re-parses it and drops the orphaned projects row."""
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    write_session(project_dir, "legacy", start)
    indexer.index_incremental()
    indexer.conn.execute("UPDATE sessions SET project_id='demo project', parser_version=14")
    indexer.conn.execute("UPDATE projects SET project_id='demo project'")
    indexer.conn.commit()

    indexer.index_incremental()
    assert indexer.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/users/testuser/work/demo-project"
    assert [r[0] for r in indexer.conn.execute("SELECT project_id FROM projects")] == [
        "/users/testuser/work/demo-project"
    ]


def test_backfill_prunes_projects_rows_no_session_references(indexer, project_dir):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    write_session(project_dir, "s1", start)
    indexer.conn.execute(
        "INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES ('gone', 'gone', '', '')"
    )
    indexer.conn.commit()
    indexer.backfill_all()
    assert [r[0] for r in indexer.conn.execute("SELECT project_id FROM projects")] == [
        "/users/testuser/work/demo-project"
    ]


def test_dot_project_resolves_to_the_same_full_path_id(indexer, project_dir, monkeypatch, capsys):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "here", start)))
    monkeypatch.setattr("os.getcwd", lambda: "/Users/testuser/work/demo-project")
    run(monkeypatch, indexer.db_path, ["resume", "--project", "."])
    assert "claude --resume here" in capsys.readouterr().out
    monkeypatch.setattr("os.getcwd", lambda: "/Users/testuser/other/demo-project")
    run(monkeypatch, indexer.db_path, ["resume", "--project", "."])
    assert capsys.readouterr().out == "No matching sessions.\n"


# -- G. migrating short ids without the transcript ----------------------------


def _frozen_short_id_row(
    indexer, project_dir, sid="frozen", cwd="/Users/testuser/work/demo-project", short="demo project"
):
    """A row indexed before full-path ids whose transcript has since been
    deleted (Claude Code prunes old ones), so it can never be re-parsed."""
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    path = write_session(project_dir, sid, start, cwd=cwd)
    indexer.index_session(file_path=str(path))
    path.unlink()
    indexer.conn.execute("UPDATE sessions SET project_id=?, parser_version=14 WHERE session_id=?", (short, sid))
    indexer.conn.execute("DELETE FROM projects")
    indexer.conn.execute(
        "INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES (?, ?, '2026-12-01', '2026-12-01')",
        (short, short),
    )
    indexer.conn.commit()
    return start


def _reopen(indexer) -> SessionIndexer:
    indexer.close()
    idx = SessionIndexer(db_path=indexer.db_path, projects_dirs=indexer.projects_dirs)
    idx.connect()
    return idx


def _projects(idx):
    return [tuple(r) for r in idx.conn.execute("SELECT project_id, name, first_seen FROM projects ORDER BY 1")]


def test_frozen_row_with_deleted_transcript_migrates_to_the_full_path_id(indexer, project_dir):
    start = _frozen_short_id_row(indexer, project_dir)
    idx = _reopen(indexer)
    try:
        assert idx.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/users/testuser/work/demo-project"
        assert _projects(idx) == [("/users/testuser/work/demo-project", "demo project", _ts(start))]
    finally:
        idx.close()


def test_migration_walks_up_to_the_ancestor_the_short_id_named(indexer, project_dir):
    """cwd /w/app/frontend no longer exists; the old short id `app` was the
    git root's display name, so the root is /w/app."""
    _frozen_short_id_row(indexer, project_dir, cwd="/w/App/frontend", short="app")
    idx = _reopen(indexer)
    try:
        assert idx.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/w/app"
        assert [p[:2] for p in _projects(idx)] == [("/w/app", "App")]
    finally:
        idx.close()


def test_migration_is_idempotent(indexer, project_dir):
    _frozen_short_id_row(indexer, project_dir)
    idx = _reopen(indexer)
    first = (_projects(idx), [tuple(r) for r in idx.conn.execute("SELECT session_id, project_id FROM sessions")])
    idx = _reopen(idx)
    try:
        second = (_projects(idx), [tuple(r) for r in idx.conn.execute("SELECT session_id, project_id FROM sessions")])
        assert first == second
    finally:
        idx.close()


def test_migration_waits_while_another_writer_holds_the_lock(indexer, project_dir):
    """A held write lock must not make connect() fail; the short id stays
    and the migration runs on a later connect."""
    import sqlite3

    _frozen_short_id_row(indexer, project_dir)
    indexer.close()
    blocker = sqlite3.connect(str(indexer.db_path))
    blocker.execute("BEGIN IMMEDIATE")
    idx = SessionIndexer(db_path=indexer.db_path, projects_dirs=indexer.projects_dirs)
    idx.migration_timeout = 0.1
    try:
        idx.connect()
        assert idx.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "demo project"
    finally:
        blocker.rollback()
        blocker.close()
    idx = _reopen(idx)
    try:
        assert idx.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/users/testuser/work/demo-project"
    finally:
        idx.close()


def test_migration_honors_project_names(indexer, project_dir, monkeypatch):
    _frozen_short_id_row(indexer, project_dir)
    monkeypatch.setattr("session_index.config.get_project_names", lambda: {"demo project": "Demo!"})
    idx = _reopen(indexer)
    try:
        assert [p[:2] for p in _projects(idx)] == [("/users/testuser/work/demo-project", "Demo!")]
    finally:
        idx.close()


def test_reparse_with_a_full_path_hint_keeps_the_id(indexer, project_dir):
    """The repo is gone, so the git walk can't run; the stored id survives."""
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "moved", start, cwd="/w/app/frontend")))
    indexer.conn.execute("UPDATE sessions SET project_id='/w/app'")
    indexer.conn.commit()
    indexer.index_incremental(force=True)
    assert indexer.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/w/app"


def test_reparse_with_a_short_hint_walks_up_to_its_ancestor(indexer, project_dir):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "moved", start, cwd="/w/app/frontend")))
    indexer.conn.execute("UPDATE sessions SET project_id='app'")
    indexer.conn.commit()
    indexer.index_incremental(force=True)
    assert indexer.conn.execute("SELECT project_id FROM sessions").fetchone()[0] == "/w/app"


@pytest.mark.parametrize(
    "cwd, known_id, expected",
    [
        ("/w/app/frontend", "/w/app", ("/w/app", "app")),
        ("/w/app/frontend", "/w/app/frontend", ("/w/app/frontend", "frontend")),
        ("/w/app/frontend", "/w/other", ("/w/app/frontend", "frontend")),
        ("/w/My-App/frontend", "my app", ("/w/my-app", "My App")),
        ("/w/app/frontend", "nomatch", ("/w/app/frontend", "frontend")),
        ("/w/app/frontend", None, ("/w/app/frontend", "frontend")),
        # Nested same-named folder: the outermost match was the old git root.
        ("/w/app/packages/app", "app", ("/w/app", "app")),
    ],
)
def test_resolve_project_identity_uses_the_hint_only_when_cwd_is_gone(cwd, known_id, expected):
    assert resolve_project_identity(cwd, known_id=known_id) == expected


def test_existing_cwd_ignores_the_hint(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    assert resolve_project_identity(str(repo), known_id="/somewhere/else")[0] == str(repo).lower()


def test_root_cwd_has_a_display_name():
    assert resolve_project_identity("/") == ("/", "/")


def test_project_names_path_keys_work_in_natural_case(project_dir, projects_root, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "session_index.config.get_project_names", lambda: {"/Users/TestUser/work/Demo-Project": "Demo!"}
    )
    idx = SessionIndexer(db_path=tmp_path / "named.db", projects_dirs=[projects_root])
    idx.connect()
    try:
        start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
        idx.index_session(file_path=str(write_session(project_dir, "named", start)))
        assert idx.conn.execute("SELECT name FROM projects").fetchone()[0] == "Demo!"
    finally:
        idx.close()


def test_exclude_project_keeps_sessions_without_a_project_name(indexer, project_dir):
    start = datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc)
    indexer.index_session(file_path=str(write_session(project_dir, "nameless", start)))
    indexer.conn.execute("UPDATE sessions SET project_name = NULL")
    indexer.conn.commit()
    assert [r["session_id"] for r in searcher_for(indexer).find(exclude_project="zzz")] == ["nameless"]


def test_dot_project_from_a_subfolder_of_a_real_repo(indexer, projects_root, tmp_path, monkeypatch, capsys):
    repo = tmp_path / "work" / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    other = tmp_path / "work" / "other"
    (other / ".git").mkdir(parents=True)
    _index_in(indexer, projects_root, "in-repo", "-work-repo", str(repo / "src"))
    _index_in(indexer, projects_root, "in-other", "-work-other", str(other))
    monkeypatch.setattr("os.getcwd", lambda: str(repo / "src"))
    run(monkeypatch, indexer.db_path, ["resume", "--project", ".", "-n", "10"])
    out = capsys.readouterr().out
    assert "claude --resume in-repo" in out
    assert "in-other" not in out


# -- E. --env and _env_label ---------------------------------------------------


@pytest.fixture
def two_envs(tmp_path):
    """One recent session in each of a personal and a work environment."""
    roots = [tmp_path / ".claude-personal" / "projects", tmp_path / ".claude-work" / "projects"]
    idx = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=roots)
    idx.connect()
    start = (NOW - timedelta(days=2)).replace(microsecond=0)
    for root, sid in zip(roots, ("personal-sess", "work-sess")):
        d = root / "-Users-testuser-work-demo-project"
        d.mkdir(parents=True)
        idx.index_session(file_path=str(write_session(d, sid, start)))
    yield idx, tmp_path
    idx.close()


@pytest.mark.parametrize("command", [["recent"], ["find"], ["find", "--week"]])
def test_env_substring_filters_session_lists(two_envs, monkeypatch, capsys, command):
    idx, _ = two_envs
    run(monkeypatch, idx.db_path, [*command, "--env", "personal"])
    out = capsys.readouterr().out
    assert "personal" in out and "env:personal" in out
    assert "work-ses" not in out and "env:work" not in out


def test_env_substring_filters_analytics(two_envs, monkeypatch, capsys):
    idx, _ = two_envs
    run(monkeypatch, idx.db_path, ["analytics", "--env", "work"])
    out = capsys.readouterr().out
    assert "📊 1 sessions" in out
    assert "env:work" in out and "env:personal" not in out


@pytest.mark.parametrize("command", [["recent"], ["find"], ["analytics"]])
def test_env_current_resolves_claude_config_dir(two_envs, monkeypatch, capsys, command):
    idx, root = two_envs
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / ".claude-work"))
    run(monkeypatch, idx.db_path, [*command, "--env", "current"])
    out = capsys.readouterr().out
    assert "env:work" in out and "env:personal" not in out


@pytest.mark.parametrize("command", [["recent"], ["find"], ["analytics"]])
def test_env_current_without_claude_config_dir_is_an_error(two_envs, monkeypatch, capsys, command):
    idx, _ = two_envs
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, idx.db_path, [*command, "--env", "current"])
    assert exc.value.code == 1
    assert "--env current requires CLAUDE_CONFIG_DIR to be set" in capsys.readouterr().err


def test_env_current_for_the_default_dir_also_matches_sibling_envs(tmp_path, monkeypatch, capsys):
    """Documents current behavior: --env is a substring match, so `current`
    with CLAUDE_CONFIG_DIR=~/.claude also matches ~/.claude-work."""
    roots = [tmp_path / ".claude" / "projects", tmp_path / ".claude-work" / "projects"]
    idx = SessionIndexer(db_path=tmp_path / "sessions.db", projects_dirs=roots)
    idx.connect()
    start = (NOW - timedelta(days=2)).replace(microsecond=0)
    for root, sid in zip(roots, ("default-sess", "work-sess")):
        d = root / "-Users-testuser-work-demo-project"
        d.mkdir(parents=True)
        idx.index_session(file_path=str(write_session(d, sid, start)))
    idx.close()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    run(monkeypatch, tmp_path / "sessions.db", ["recent", "--env", "current"])
    out = capsys.readouterr().out
    assert "env:claude" in out and "env:work" in out


@pytest.mark.parametrize(
    "source_env, label",
    [
        ("/Users/craig/.claude-personal/projects", "env:personal"),
        ("/Users/craig/.claude-work/projects", "env:work"),
        ("/Users/craig/.claude/projects", "env:claude"),
        ("/Users/craig/.claude-work/projects/", "env:work"),
        ("/custom/sessions", "env:sessions"),
        ("/custom/.claude-bedrock", "env:bedrock"),
    ],
)
def test_env_label(source_env, label):
    assert cli._env_label(source_env) == label
