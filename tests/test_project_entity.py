"""Integration tests for the F5 projects entity: cwd/git_branch/cc_version/entrypoint
capture on sessions, and the projects dimension table (fixes B6, G6)."""

from tests.conftest import copy_fixture, fixture_path


def parse(indexer, name, project_dir):
    path = copy_fixture(name, project_dir)
    return indexer._parse_session(path)


def test_stable_cwd_branch_version_entrypoint_are_captured(indexer, project_dir):
    data = parse(indexer, "basic-session", project_dir)

    assert data["cwd"] == "/Users/testuser/work/demo-project"
    assert data["git_branch"] == "main"
    assert data["cc_version"] == "2.1.100"
    assert data["entrypoint"] == "cli"
    assert data["project_id"] == "/users/testuser/work/demo-project"


def test_cwd_uses_most_common_and_branch_uses_last_seen(indexer, project_dir):
    data = parse(indexer, "multi-cwd-session", project_dir)

    assert data["cwd"] == "/Users/testuser/work/widget-app"
    assert data["git_branch"] == "feature-x"
    assert data["cc_version"] == "2.1.100"
    assert data["project_id"] == "/users/testuser/work/widget-app"


def test_indexing_a_session_creates_a_projects_row(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute(
        "SELECT * FROM projects WHERE project_id=?", ("/users/testuser/work/demo-project",)
    ).fetchone()
    assert row is not None
    assert row["name"] == "demo project"
    assert row["first_seen"] is not None
    assert row["last_seen"] is not None


def test_session_row_carries_project_id_fk(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute(
        "SELECT project_id, cwd, git_branch, cc_version, entrypoint FROM sessions WHERE session_id=?",
        ("basic-session",),
    ).fetchone()
    assert row["project_id"] == "/users/testuser/work/demo-project"
    assert row["cwd"] == "/Users/testuser/work/demo-project"
    assert row["git_branch"] == "main"
    assert row["cc_version"] == "2.1.100"
    assert row["entrypoint"] == "cli"


def test_same_named_project_dirs_under_different_parents_are_two_projects_rows(indexer, projects_root):
    """project-merge-a's cwd is /Users/testuser/Business/Time-Tracking and
    project-merge-b's /Users/testuser/work/time-tracking: same folder name,
    different parents, so with full-path ids they are two projects that share
    a display name (fix-session-accounting)."""
    dir_a = projects_root / "-Users-testuser-Business-Time-Tracking"
    dir_a.mkdir()
    dir_b = projects_root / "-Users-testuser-work-time-tracking"
    dir_b.mkdir()

    path_a = fixture_path("project-merge-a")
    path_b = fixture_path("project-merge-b")
    import shutil

    shutil.copy(path_a, dir_a / "project-merge-a.jsonl")
    shutil.copy(path_b, dir_b / "project-merge-b.jsonl")

    indexer.backfill_all()

    rows = indexer.conn.execute("SELECT project_id, name FROM projects ORDER BY project_id").fetchall()
    assert [(r["project_id"], r["name"].lower()) for r in rows] == [
        ("/users/testuser/business/time-tracking", "time tracking"),
        ("/users/testuser/work/time-tracking", "time tracking"),
    ]

    session_rows = indexer.conn.execute("SELECT session_id, project_id FROM sessions ORDER BY session_id").fetchall()
    assert [r["project_id"] for r in session_rows] == [r["project_id"] for r in rows]


def test_raw_project_folder_name_is_still_kept_on_sessions(indexer, project_dir):
    path = copy_fixture("basic-session", project_dir)
    indexer.index_session(file_path=str(path))

    row = indexer.conn.execute("SELECT project FROM sessions WHERE session_id=?", ("basic-session",)).fetchone()
    assert row["project"] == "-Users-testuser-work-demo-project"
