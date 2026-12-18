"""Unit tests for resolve_project_identity (F5, fixes B6/G6)."""

from session_index.indexer import resolve_project_identity


def test_uses_git_root_when_cwd_is_nested_inside_a_repo(tmp_path):
    repo = tmp_path / "my-repo"
    repo.mkdir()
    (repo / ".git").mkdir()
    nested = repo / "src" / "lib"
    nested.mkdir(parents=True)

    project_id, display = resolve_project_identity(str(nested))

    assert display == "my repo"
    assert project_id == "my repo"


def test_falls_back_to_last_segment_when_no_git_root(tmp_path):
    plain_dir = tmp_path / "scratch-notes"
    plain_dir.mkdir()

    project_id, display = resolve_project_identity(str(plain_dir))

    assert display == "scratch notes"
    assert project_id == "scratch notes"


def test_falls_back_to_last_segment_when_path_does_not_exist():
    project_id, display = resolve_project_identity("/Users/testuser/work/demo-project")

    assert display == "demo project"
    assert project_id == "demo project"


def test_empty_cwd_returns_none():
    assert resolve_project_identity("") == (None, None)
    assert resolve_project_identity(None) == (None, None)


def test_merges_case_insensitively():
    a = resolve_project_identity("/Users/testuser/Business/Time-Tracking")
    b = resolve_project_identity("/Users/testuser/work/time-tracking")

    assert a[0] == b[0] == "time tracking"
