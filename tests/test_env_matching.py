"""--env matching (OpenSpec change fix-env-exact-match): `current` and a path
match one environment directory exactly, and a name matches the env label shown
in output exactly, so `.claude` doesn't also match `.claude-work` and `work`
doesn't match `.claude-work2`."""

from datetime import timedelta

import pytest

from session_index.analyzer import analytics
from session_index.indexer import SessionIndexer
from tests.test_session_accounting import NOW, run, write_session

ENVS = (".claude", ".claude-work", ".claude-work2")


@pytest.fixture(autouse=True)
def no_real_transcripts(tmp_path, monkeypatch):
    """Keep the CLI's first-run backfill away from real ~/.claude transcripts."""
    empty = tmp_path / "no-transcripts"
    empty.mkdir()
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", str(empty))


@pytest.fixture
def three_envs(tmp_path):
    """One recent session in each of ~/.claude, ~/.claude-work, ~/.claude-work2;
    session ids are `<label>-sess`."""
    db = tmp_path / "sessions.db"
    roots = [tmp_path / env / "projects" for env in ENVS]
    idx = SessionIndexer(db_path=db, projects_dirs=roots)
    idx.connect()
    start = (NOW - timedelta(days=2)).replace(microsecond=0)
    for root, label in zip(roots, ("claude", "work", "work2"), strict=True):
        d = root / "-Users-testuser-work-demo-project"
        d.mkdir(parents=True)
        idx.index_session(file_path=str(write_session(d, f"{label}-sess", start)))
    idx.close()
    return db, tmp_path


def _listed(capsys) -> set[str]:
    """Which fixture sessions were listed, by session id (independent of env_name)."""
    out = capsys.readouterr().out
    return {label for label in ("claude", "work", "work2") if f"{label}-se" in out}


@pytest.mark.parametrize("name, expected", [("claude", {"claude"}), ("work", {"work"}), ("work2", {"work2"})])
def test_env_name_matches_the_label_exactly(three_envs, monkeypatch, capsys, name, expected):
    db, _ = three_envs
    run(monkeypatch, db, ["recent", "--env", name])
    assert _listed(capsys) == expected


@pytest.mark.parametrize("env_dir, expected", [(".claude", {"claude"}), (".claude-work", {"work"})])
def test_env_current_matches_only_that_directory(three_envs, monkeypatch, capsys, env_dir, expected):
    db, root = three_envs
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / env_dir))
    run(monkeypatch, db, ["find", "--env", "current"])
    assert _listed(capsys) == expected


@pytest.mark.parametrize("suffix", ["", "/projects", "/projects/"])
def test_env_path_matches_that_directory_exactly(three_envs, monkeypatch, capsys, suffix):
    db, root = three_envs
    run(monkeypatch, db, ["recent", "--env", f"{root / '.claude-work'}{suffix}"])
    assert _listed(capsys) == {"work"}


def test_analytics_env_name_is_exact(three_envs, monkeypatch, capsys):
    db, _ = three_envs
    run(monkeypatch, db, ["analytics", "--env", "work"])
    out = capsys.readouterr().out
    assert "📊 1 sessions" in out


def test_analytics_api_env_name_is_exact(three_envs):
    db, _ = three_envs
    assert analytics(env="work", db_path=db)["overview"]["total_sessions"] == 1


def test_unknown_env_name_lists_the_known_ones(three_envs, monkeypatch, capsys):
    db, _ = three_envs
    with pytest.raises(SystemExit) as exc:
        run(monkeypatch, db, ["recent", "--env", "pers"])
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "No environment named 'pers'" in err
    assert "claude, work, work2" in err


def test_env_current_with_no_sessions_there_is_empty_not_an_error(three_envs, monkeypatch, capsys):
    db, root = three_envs
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / ".claude-personal"))
    run(monkeypatch, db, ["recent", "--env", "current"])
    out = capsys.readouterr()
    assert "Last 0 sessions" in out.out
    assert out.err == ""


def test_env_path_expands_home(three_envs, monkeypatch, capsys):
    db, root = three_envs
    monkeypatch.setenv("HOME", str(root))
    run(monkeypatch, db, ["recent", "--env", "~/.claude-work"])
    assert _listed(capsys) == {"work"}


def test_env_relative_path_is_resolved_against_cwd(three_envs, monkeypatch, capsys):
    db, root = three_envs
    monkeypatch.chdir(root)
    run(monkeypatch, db, ["recent", "--env", "./.claude-work"])
    assert _listed(capsys) == {"work"}


def test_env_current_with_a_relative_config_dir(three_envs, monkeypatch, capsys):
    """A relative CLAUDE_CONFIG_DIR with no `/` is still a directory, not a name."""
    db, root = three_envs
    monkeypatch.chdir(root)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", ".claude-work")
    run(monkeypatch, db, ["recent", "--env", "current"])
    assert _listed(capsys) == {"work"}


def test_env_path_matching_nothing_warns_with_known_dirs(three_envs, monkeypatch, capsys):
    db, root = three_envs
    run(monkeypatch, db, ["recent", "--env", "/.claude/"])
    out = capsys.readouterr()
    assert "Last 0 sessions" in out.out
    assert "No indexed sessions come from /.claude" in out.err
    assert str(root / ".claude-work" / "projects") in out.err
