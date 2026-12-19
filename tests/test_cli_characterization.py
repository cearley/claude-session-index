"""Characterization tests for `sessions` (cli.py:main), pinning today's actual
output before the dispatch-flattening refactor (Phase P0, Step 0). `main()` had
zero test coverage: the 135 pre-existing tests exercise SessionIndexer/
SessionSearch/analyzer directly, never cli.main()'s dispatch. These tests are
the regression harness for Steps 1 and 3; they assert on literal captured
stdout (capsys), not behavior correctness -- the point is to notice any change
in output, not to judge whether today's output is ideal.

Env-derived strings (env:<label>, CLAUDE_CONFIG_DIR=<dir>) depend on pytest's
tmp_path, not on anything this refactor touches, so those pieces are built
from tmp_path directly rather than hardcoded.
"""

import sys

import pytest

from session_index import cli
from tests.conftest import copy_fixture

FIXTURE_NAMES = [
    "basic-session",
    "compaction-session",
    "files-touched-session",
    "agent-skill-session",
    "custom-title-session",
    "tmp-cwd-session",
]


@pytest.fixture
def seeded_db(indexer, project_dir):
    """Index all six representative fixtures into one db, return its path."""
    for name in FIXTURE_NAMES:
        path = copy_fixture(name, project_dir)
        indexer.index_session(file_path=str(path))
    return indexer.db_path


def run_cli(monkeypatch, db_path, args):
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db_path), *args])
    cli.main()


def test_stats(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["stats"])
    out = capsys.readouterr().out
    assert out == (
        "\n📊 Database overview\n"
        "════════════════════════════════════════\n"
        "  Sessions:  6\n"
        "  Topics:    1\n"
        "  Tools:     8 distinct\n"
        "  Agents:    1 distinct\n"
        "  Range:     2026-01-15 → 2026-06-01\n"
        "\n  📁 By project\n"
        "  ────────────────────────────────────\n"
        "  -Users-testuser-work-demo-project      6\n"
        "\n  🔧 Top tools\n"
        "  ────────────────────────────────────\n"
        "  Read                           2\n"
        "  Edit                           2\n"
        "  Write                          1\n"
        "  Skill                          1\n"
        "  NotebookEdit                   1\n"
        "  Grep                           1\n"
        "  Bash                           1\n"
        "  Agent                          1\n"
        "\n"
    )


def test_recent_excludes_automated_by_default(seeded_db, project_dir, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["recent", "10"])
    out = capsys.readouterr().out
    env_label = f"env:{project_dir.parents[1].name}"
    assert out.startswith("\n📋 Last 3 sessions\n\n")
    assert "◆ files-to · Update the setup-memory-workflow skill." in out
    assert "◆ compacti ·" in out
    assert "◆ basic-se · Please read config.py and tell me what it does." in out
    assert "tmp-cwd-" not in out
    assert "custom-t" not in out
    assert "agent-sk" not in out
    assert f"2026-01-15 · {env_label} · -Users-testuser-work-demo-project · Personal · 1 exchanges" in out
    assert "→ claude --resume basic-session" in out


def test_recent_include_automated(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["recent", "10", "--include-automated"])
    out = capsys.readouterr().out
    assert out.startswith("\n📋 Last 6 sessions\n\n")
    for sid in FIXTURE_NAMES:
        assert f"→ claude --resume {sid}" in out


def test_find_by_project(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["find", "--project", "demo"])
    out = capsys.readouterr().out
    assert out.startswith("\n📋 3 sessions\n\n")
    assert "→ claude --resume files-touched-session" in out
    assert "→ claude --resume compaction-session" in out
    assert "→ claude --resume basic-session" in out


def test_find_compacted_only(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["find", "--compacted"])
    out = capsys.readouterr().out
    assert out.startswith("\n📋 1 sessions\n\n")
    assert "compacted" in out
    assert "→ claude --resume compaction-session" in out


def test_find_no_matches(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["find", "--project", "nonexistent-xyz"])
    out = capsys.readouterr().out
    assert out == "No sessions match those filters.\n"


def test_tools_top(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["tools"])
    out = capsys.readouterr().out
    assert out == (
        "\n🔧 Top tools across all sessions\n\n"
        "  Read                            2 uses  (2 sessions)\n"
        "  Edit                            2 uses  (1 sessions)\n"
        "  Write                           1 uses  (1 sessions)\n"
        "  Skill                           1 uses  (1 sessions)\n"
        "  NotebookEdit                    1 uses  (1 sessions)\n"
        "  Grep                            1 uses  (1 sessions)\n"
        "  Bash                            1 uses  (1 sessions)\n"
        "  Agent                           1 uses  (1 sessions)\n"
    )


def test_tools_specific(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["tools", "Read"])
    out = capsys.readouterr().out
    assert out == (
        "\n🔧 Sessions using 'Read'\n\n"
        "  ◆ basic-se · Read ×1  Please read config.py and tell me what it does.\n"
        "  ◆ files-to · Read ×1  Update the setup-memory-workflow skill.\n"
    )


def test_skills_top(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["skills"])
    out = capsys.readouterr().out
    assert out == (
        "\n🧩 Top skills/slash-commands across all sessions\n\n"
        "  save-session                   (tool )      1 uses  (1 sessions)\n"
    )


def test_skills_specific_no_match(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["skills", "Agent"])
    out = capsys.readouterr().out
    assert out == "\n🧩 Sessions using 'Agent'\n\n"


def test_files_path_substring(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["files", "setup-memory"])
    out = capsys.readouterr().out
    assert out == (
        "\n📄 2 matches for 'setup-memory'\n\n"
        "  ◆ files-to · 2026-03-01 · Read ×1  "
        "/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md\n"
        "    Update the setup-memory-workflow skill.\n"
        "  ◆ files-to · 2026-03-01 · Edit ×2  "
        "/Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md\n"
        "    Update the setup-memory-workflow skill.\n"
    )


def test_files_by_session(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["files", "--session", "files-touched-session"])
    out = capsys.readouterr().out
    assert out == (
        "\n📄 Files touched in files-to\n\n"
        "  Write         ×1    /Users/testuser/work/demo-project/README.md\n"
        "  NotebookEdit  ×1    /Users/testuser/work/demo-project/analysis.ipynb\n"
        "  Edit          ×2    /Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md\n"
        "  Read          ×1    /Users/testuser/work/demo-project/skills/setup-memory-workflow/SKILL.md\n"
    )


def test_topics(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["topics", "compaction-session"])
    out = capsys.readouterr().out
    assert "╭─── This session is being continued from a previous conversation that ran out of ... ─" in out
    assert "│ 2026-02-01T09:00 · -Users-testuser-work-demo-project" in out
    assert "💬 Topic timeline (1 entries)" in out
    assert "[compaction_summary  ] 2026-02-01T10:35" in out


def test_topics_by_prefix(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["topics", "compaction-ses"])
    out = capsys.readouterr().out
    assert "💬 Topic timeline (1 entries)" in out


def test_topics_no_match(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["topics", "zzznotasession"])
    out = capsys.readouterr().out
    assert out == "No session found matching: zzznotasession\n"


def test_context(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["context", "compaction-session"])
    out = capsys.readouterr().out
    assert "╭─── This session is being continued from a previous conversation that ran out of ... ─" in out
    assert "│ 2026-02-01 · -Users-testuser-work-demo-project · 2 exchanges · 95min" in out
    assert "│ → claude --resume compaction-session" in out
    assert "All exchanges (3 shown):" in out
    assert "🧑 Let's refactor the auth module." in out
    assert "🤖 Sure, starting now." in out
    assert "🧑 Great, now also add rate limiting." in out
    assert "🤖 Added rate limiting to the login endpoint." in out


def test_search_bare_query(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["search", "auth module"])
    out = capsys.readouterr().out
    assert out.startswith('\n🔍 1 results for "auth module"\n\n')
    assert "◆ compacti ·" in out
    assert '"Let\'s refactor the auth module. Great, now also add rate limiting."' in out
    assert "→ claude --resume compaction-session" in out


def test_search_no_results(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["search", "zzznomatch"])
    out = capsys.readouterr().out
    assert out == "No results for: zzznomatch\n"


def test_search_with_context_flag(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["search", "auth", "--context"])
    out = capsys.readouterr().out
    assert '\n🔍 1 results for "auth"\n\n' in out
    assert "┌─ Feb 01, 09:00" in out
    assert "🧑 Let's refactor the auth module." in out
    assert "🤖 Sure, starting now." in out


def test_bare_text_defaults_to_search(seeded_db, monkeypatch, capsys):
    """No subcommand, no leading `-`: the whole argv is treated as a search
    query (cli.py's pre-argparse interception). --db-path can't be combined
    with this form (it isn't a per-subcommand argparse option and the
    rewrite inserts the subcommand before any flags), so the db path is
    patched directly on config instead."""
    monkeypatch.setattr(cli.config, "get_db_path", lambda *a, **k: seeded_db)
    monkeypatch.setattr(sys, "argv", ["sessions", "auth", "module"])
    cli.main()
    out = capsys.readouterr().out
    assert out.startswith('\n🔍 1 results for "auth module"\n\n')
    assert "→ claude --resume compaction-session" in out


def test_analytics_overview(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["analytics"])
    out = capsys.readouterr().out
    assert "Session analytics — all time" in out
    assert "📊 3 sessions · 0.1h active (1.6h wall-clock) · avg 1.7min active/session · avg 1.3 exchanges" in out
    assert "⏱  Time per client" in out
    assert "Personal                      3 sessions     0.1h active (1.6h wall-clock)  avg 1.3 exchanges" in out
    assert "📁 By project" in out
    assert "demo project                  3 sessions     0.1h active (1.6h wall-clock)" in out
    assert "🔧 Top tools" in out
    assert "💬 Most discussed topics" in out


def test_analytics_week_is_empty_for_old_fixtures(seeded_db, monkeypatch, capsys):
    """All fixtures are dated early-to-mid 2026; `--week` filters to the last
    7 days from whenever the test runs, so this is always empty -- a stable
    assertion regardless of today's actual date."""
    run_cli(monkeypatch, seeded_db, ["analytics", "--week"])
    out = capsys.readouterr().out
    assert "Session analytics — this week" in out
    assert "📊 0 sessions · 0h active (0h wall-clock) · avg 0min active/session · avg 0 exchanges" in out


def test_activity_default_table(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity"])
    out = capsys.readouterr().out
    assert out == (
        "  2026-03-01                      00:00  (1 sessions)  Update the setup-memory-workflow skill.\n"
        "  2026-02-01                      00:05  (1 sessions)  This session is being continued from a "
        "previous conversation that ran out of ...\n"
        "  2026-01-15                      00:00  (1 sessions)  Please read config.py and tell me what it does.\n"
    )


def test_activity_json(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--format", "json"])
    out = capsys.readouterr().out
    assert '"day": "2026-03-01"' in out
    assert '"active_minutes": 0' in out
    assert '"day": "2026-02-01"' in out
    assert '"active_minutes": 5' in out
    assert '"session_ids": "compaction-session"' in out


def test_activity_csv(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--format", "csv"])
    out = capsys.readouterr().out
    assert out == (
        "day,active_minutes,duration,session_count,description\n"
        "2026-03-01,0,00:00,1,Update the setup-memory-workflow skill.\n"
        "2026-02-01,5,00:05,1,This session is being continued from a previous conversation that ran out of ...\n"
        "2026-01-15,0,00:00,1,Please read config.py and tell me what it does.\n"
    )


def test_activity_md(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--format", "md"])
    out = capsys.readouterr().out
    assert out == (
        "| day | duration | sessions |\n"
        "|---|---|---|\n"
        "| 2026-03-01 | 00:00 | 1 |\n"
        "| 2026-02-01 | 00:05 | 1 |\n"
        "| 2026-01-15 | 00:00 | 1 |\n"
    )


def test_activity_freshbooks(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--format", "freshbooks"])
    out = capsys.readouterr().out
    assert out == (
        "Date,Duration,Client/Project,Description\n"
        "2026-03-01,00:00,Personal,Update the setup-memory-workflow skill.\n"
        "2026-02-01,00:05,Personal,This session is being continued from a previous conversation that ran out of ...\n"
        "2026-01-15,00:00,Personal,Please read config.py and tell me what it does.\n"
    )


def test_activity_by_project_freshbooks_has_no_date(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--by", "project", "--format", "freshbooks"])
    out = capsys.readouterr().out
    assert out == (
        "Date,Duration,Client/Project,Description\n"
        ',00:05,Personal,"Please read config.py and tell me what it does.,This session is being continued from a '
        'previous conversation that ran out of ...,Update the setup-memory-workflow skill."\n'
    )


def test_activity_by_project_day_json_keys_follow_by_order(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--by", "project,day", "--format", "json"])
    out = capsys.readouterr().out
    rows = [
        ("2026-03-01", 0, "files-touched-session", "Update the setup-memory-workflow skill."),
        (
            "2026-02-01",
            5,
            "compaction-session",
            "This session is being continued from a previous conversation that ran out of ...",
        ),
        ("2026-01-15", 0, "basic-session", "Please read config.py and tell me what it does."),
    ]
    objects = [
        "  {\n"
        '    "project": "demo project",\n'
        f'    "day": "{day}",\n'
        f'    "active_minutes": {minutes},\n'
        '    "session_count": 1,\n'
        '    "clients": "Personal",\n'
        '    "projects": "demo project",\n'
        f'    "session_ids": "{sid}",\n'
        f'    "titles": "{title}"\n'
        "  }"
        for day, minutes, sid, title in rows
    ]
    assert out == "[\n" + ",\n".join(objects) + "\n]\n"


def test_activity_week_is_empty_for_old_fixtures(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["activity", "--week"])
    out = capsys.readouterr().out
    assert out == "No activity in range.\n"


def test_resume_by_project(seeded_db, project_dir, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["resume", "--project", "demo"])
    out = capsys.readouterr().out
    claude_config_dir = str(project_dir.parents[1])
    assert "╭─── Update the setup-memory-workflow skill. ─" in out
    assert "🧑 Update the setup-memory-workflow skill." in out
    assert "Files touched:" in out
    assert "Write         /Users/testuser/work/demo-project/README.md" in out
    assert f"→ cd /Users/testuser/work/demo-project && CLAUDE_CONFIG_DIR={claude_config_dir} " in out
    assert "claude --resume files-touched-session" in out
    assert "🧑 Let's refactor the auth module." in out
    assert "🤖 Added rate limiting to the login endpoint." in out
    assert "Last compaction summary: This session is being continued" in out
    assert "🧑 Please read config.py and tell me what it does." in out
    assert "🤖 No matching env var found; config.py just hardcodes DEBUG=True." in out


def test_resume_no_matches(seeded_db, monkeypatch, capsys):
    run_cli(monkeypatch, seeded_db, ["resume", "--project", "zzznotaproject"])
    out = capsys.readouterr().out
    assert out == "No matching sessions.\n"


def test_index_single_session(indexer, project_dir, projects_root, monkeypatch, capsys):
    """Seed one session already indexed so `ensure_indexed`'s auto-backfill
    (triggered whenever the db is empty) doesn't kick in and scan the real
    ~/.claude/projects. `basic-session` is on disk but not yet indexed, so
    `index --session` has something fresh to do."""
    indexer.index_session(file_path=str(copy_fixture("compaction-session", project_dir)))
    copy_fixture("basic-session", project_dir)

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "sessions",
            "--db-path",
            str(indexer.db_path),
            "--projects-dir",
            str(projects_root),
            "index",
            "--session",
            "basic-session",
        ],
    )
    cli.main()
    out = capsys.readouterr().out
    assert out == "Indexed: basic-session\n"


def test_index_incremental_with_no_new_sessions(indexer, project_dir, tmp_path, monkeypatch, capsys):
    indexer.index_session(file_path=str(copy_fixture("compaction-session", project_dir)))
    empty_projects_root = tmp_path / "empty-projects"
    empty_projects_root.mkdir()

    monkeypatch.setattr(
        sys,
        "argv",
        ["sessions", "--db-path", str(indexer.db_path), "--projects-dir", str(empty_projects_root), "index"],
    )
    cli.main()
    out = capsys.readouterr().out
    assert out == "Incremental: 0 new/updated, 0 unchanged, 0 errors\n"
