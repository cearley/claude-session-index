"""`sessions skills --retired` (A4 D8): which used skills and slash commands have no definition on disk. Config dirs,
plugins and projects are all under tmp paths."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import skill_inventory
from session_index.indexer import SessionIndexer
from tests.test_footprint_cli import _run


def skill(folder: Path, name: str | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    head = f"---\ndescription: x\nname: {name}\n---\n" if name else ""
    (folder / "SKILL.md").write_text(f"{head}Do it.\nname: not-this\n")


def command(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("Do it.")


class Setup:
    """A tmp config dir and repo, an index of uses, and `retired()` over them."""

    def __init__(self, indexer: SessionIndexer, tmp_path: Path) -> None:
        self.conn = indexer.conn
        self.db = indexer.db_path
        self.config = tmp_path / ".claude-x"
        self.projects = self.config / "projects"
        self.projects.mkdir(parents=True)
        self.repo = tmp_path / "above" / "repo"
        (self.repo / ".git").mkdir(parents=True)
        self.count = 0

    def use(self, *names: str, cwd: Path | None = None, ts: str = "2026-12-01T10:00:00Z", owner: str = "") -> str:
        """One session (or `owner`, a child key) that used each name once; returns its key."""
        self.count += 1
        sid = owner or f"s{self.count}"
        if not owner:
            self.conn.execute(
                "INSERT INTO sessions (session_id, project, file_path, indexed_at, cwd) VALUES (?, 'p', '/x', 'n', ?)",
                (sid, str(cwd or self.repo)),
            )
        for seq, name in enumerate(names):
            kind = "slash" if name.startswith("/") else "skill"
            row = (sid, seq, ts, kind, name)
            self.conn.execute(
                "INSERT INTO session_events (session_id, seq, ts, kind, name) VALUES (?, ?, ?, ?, ?)", row
            )
            self.conn.execute(
                "INSERT INTO session_skills (session_id, skill_name, source, use_count) VALUES (?, ?, ?, 1)"
                " ON CONFLICT DO UPDATE SET use_count = use_count + 1",
                (sid, name, "slash" if kind == "slash" else "tool"),
            )
        self.conn.commit()
        return sid

    def plugin(self, key: str, root: Path) -> None:
        path = self.config / "plugins" / "installed_plugins.json"
        path.parent.mkdir(exist_ok=True)
        data = json.loads(path.read_text()) if path.exists() else {"version": 2, "plugins": {}}
        data["plugins"].setdefault(key, []).append({"scope": "user", "installPath": str(root)})
        path.write_text(json.dumps(data))

    def retired(self, *, agents: bool = False) -> list[str]:
        return [r.name for r in skill_inventory.retired(self.conn, [self.projects], agents=agents)]


@pytest.fixture
def setup(indexer: SessionIndexer, tmp_path: Path) -> Setup:
    return Setup(indexer, tmp_path)


def test_user_skill_defined(setup: Setup) -> None:
    skill(setup.config / "skills" / "save-session")
    command(setup.config / "commands" / "tidy.md")
    setup.use("save-session", "/save-session", "/tidy", "gone")
    assert setup.retired() == ["gone"]


def test_synced_skill_defined(setup: Setup) -> None:
    skill(setup.config / "skills" / "synced" / "pdf")
    setup.use("pdf")
    assert setup.retired() == []


def test_plugin_skill_namespaced(setup: Setup, tmp_path: Path) -> None:
    root = tmp_path / "sp" / "6.4.1"
    skill(root / "skills" / "brainstorming")
    command(root / "commands" / "plan.md")
    setup.plugin("superpowers@official", root)
    setup.use("superpowers:brainstorming", "brainstorming", "/superpowers:plan", "other:brainstorming", "/plan-x")
    assert setup.retired() == ["/plan-x", "other:brainstorming"]


def test_plugin_command_needs_its_prefix(setup: Setup, tmp_path: Path) -> None:
    command(tmp_path / "pl" / "commands" / "deploy.md")
    setup.plugin("pl@m", tmp_path / "pl")
    setup.use("/pl:deploy", "/deploy")
    assert setup.retired() == ["/deploy"]


def test_plugin_skill_at_top_level(setup: Setup, tmp_path: Path) -> None:
    skill(tmp_path / "cq" / "clean-code")
    setup.plugin("code-quality@m", tmp_path / "cq")
    setup.use("code-quality:clean-code")
    assert setup.retired() == []


def test_every_install_of_a_plugin_counts(setup: Setup, tmp_path: Path) -> None:
    for version in ("1.0", "2.0"):
        skill(tmp_path / version / "skills" / f"v{version[0]}")
        setup.plugin("p@m", tmp_path / version)
    setup.use("p:v1", "p:v2")
    assert setup.retired() == []


@pytest.mark.parametrize("written", ["omc-plan", '"omc-plan"', "'omc-plan'", "omc-plan  # why", "omc:omc-plan"])
def test_frontmatter_name_defined(setup: Setup, tmp_path: Path, written: str) -> None:
    skill(tmp_path / "omc" / "skills" / "plan", written)
    setup.plugin("omc@m", tmp_path / "omc")
    setup.use("omc:omc-plan", "omc:plan", "omc-plan", "omc:omc:omc-plan", "not-this")
    assert setup.retired() == ["not-this", "omc:omc:omc-plan"]


def test_plugin_root_skill_defined(setup: Setup, tmp_path: Path) -> None:
    skill(tmp_path / "rv", "review-it")
    skill(tmp_path / "solo")
    setup.plugin("reviewer@m", tmp_path / "rv")
    setup.plugin("solo@m", tmp_path / "solo")
    setup.use("reviewer:review-it", "solo:solo", "reviewer:rv")
    assert setup.retired() == ["reviewer:rv"]


def test_project_command_subfolder(setup: Setup) -> None:
    command(setup.repo / ".claude" / "commands" / "opsx" / "apply.md")
    setup.use("/opsx:apply", "/apply")
    assert setup.retired() == ["/apply"]


def test_project_definition_counts_only_where_it_was_used(setup: Setup, tmp_path: Path) -> None:
    skill(setup.repo / ".claude" / "skills" / "deploy")
    setup.use("deploy", cwd=tmp_path / "elsewhere")
    assert setup.retired() == ["deploy"]
    setup.use("deploy")
    assert setup.retired() == []


def test_parent_folders_up_to_repo_root(setup: Setup) -> None:
    skill(setup.repo / ".claude" / "skills" / "deploy")
    skill(setup.repo.parent / ".claude" / "skills" / "other")
    setup.use("deploy", "other", cwd=setup.repo / "packages" / "web")
    assert setup.retired() == ["other"]


def test_outside_a_repo_only_the_folder_itself(setup: Setup, tmp_path: Path) -> None:
    skill(tmp_path / "loose" / ".claude" / "skills" / "here")
    skill(tmp_path / ".claude" / "skills" / "up")
    setup.use("here", "up", cwd=tmp_path / "loose")
    assert setup.retired() == ["up"]


def test_nested_skill_defined(setup: Setup) -> None:
    skill(setup.repo / "apps" / "web" / ".claude" / "skills" / "deploy")
    skill(setup.repo.parent / "out" / ".claude" / "skills" / "deploy")
    setup.use("apps/web:deploy", "../out:deploy", "apps/api:deploy")
    assert setup.retired() == ["../out:deploy", "apps/api:deploy"]


def test_builtin_defined(setup: Setup) -> None:
    setup.use("/clear", "/quit", "code-review", "/vim")
    assert setup.retired() == ["/vim"]


def test_builtin_list_is_sorted_names() -> None:
    lines = skill_inventory.BUILTIN_FILE.read_text().splitlines()
    names = [line for line in lines if not line.startswith("#")]
    assert names == sorted(set(names))
    assert not [n for n in names if n != n.strip() or n.startswith("/") or not n]


@pytest.mark.parametrize("text", ["{", "[]", '{"plugins": []}', '{"plugins": {"a@m": {}, "b@m": [3, {"x": 1}]}}'])
def test_bad_plugin_list_ignored(setup: Setup, text: str) -> None:
    (setup.config / "plugins").mkdir()
    (setup.config / "plugins" / "installed_plugins.json").write_text(text)
    skill(setup.config / "skills" / "mine")
    setup.use("mine", "gone")
    assert setup.retired() == ["gone"]


def test_unclosed_or_missing_frontmatter(tmp_path: Path) -> None:
    path = tmp_path / "SKILL.md"
    for text, expected in (
        ("", None),
        ("name: x\n", None),
        ("---\nname: x\n", "x"),
        ("---\ntitle: y\n---\nname: x\n", None),
        ("---\nmetadata:\n  name: x\n---\n", None),
    ):
        path.write_text(text)
        assert skill_inventory.frontmatter_name(path) == expected, text
    assert skill_inventory.frontmatter_name(tmp_path / "none") is None


def test_retired_listed(setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    name = "timesheet-tools:month-calendar"
    setup.use(name, name, name, ts="2026-10-01T10:00:00Z")
    setup.use(name, name, ts="2026-11-02T10:00:00Z")
    setup.use(name, ts="2026-09-01T10:00:00Z")
    setup.use("/newer", ts="2026-12-02T10:00:00Z")
    code, out, err = _run(monkeypatch, capsys, setup.db, "--projects-dir", str(setup.projects), "skills", "--retired")
    assert (code, err) == (0, "")
    lines = [line.split() for line in out.splitlines() if line.startswith("  ")]
    assert lines == [
        ["2026-12-02", "/newer", "(slash)", "1", "uses", "(1", "sessions)"],
        ["2026-11-02", name, "(tool", ")", "6", "uses", "(3", "sessions)"],
    ]
    assert out.rstrip().endswith(skill_inventory.NOTE)


def test_session_without_an_event_log_counts(setup: Setup) -> None:
    skill(setup.repo / ".claude" / "skills" / "in-project")
    setup.use("/clear")  # gives the folder's cwd
    old = setup.use("old-one", "in-project")
    setup.conn.execute("DELETE FROM session_events WHERE session_id = ?", (old,))
    setup.conn.execute("UPDATE sessions SET cwd = NULL, end_time = '2026-02-03T10:00:00Z' WHERE session_id = ?", (old,))
    (found,) = skill_inventory.retired(setup.conn, [setup.projects], agents=False)
    assert (found.name, found.total, found.last_ts) == ("old-one", 1, "2026-02-03T10:00:00Z")


def test_nothing_retired(setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    setup.use("/clear")
    code, out, _ = _run(monkeypatch, capsys, setup.db, "--projects-dir", str(setup.projects), "skills", "--retired")
    assert (code, out.strip()) == (0, skill_inventory.NOTHING)


def test_agents_adds_children(setup: Setup) -> None:
    sid = setup.use("/clear")
    key = f"{sid}/a1"
    setup.conn.execute(
        "INSERT INTO session_subagents (agent_key, session_id, agent_id, ended, file_path) VALUES (?, ?, 'a1', 'x', '/c')",
        (key, sid),
    )
    skill(setup.repo / ".claude" / "skills" / "project-one")
    setup.use("child-only", "project-one", owner=key)
    assert setup.retired() == []
    assert setup.retired(agents=True) == ["child-only"]


def test_retired_with_name_is_an_error(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    setup.use("/clear")
    code, out, err = _run(monkeypatch, capsys, setup.db, "skills", "save-session", "--retired")
    assert (code, out) == (2, "")
    assert "not both" in err


def test_script_mode(setup: Setup, tmp_path: Path) -> None:
    setup.use("/clear", "/gone-for-good")
    script = Path(skill_inventory.__file__).parent / "cli.py"
    args = ["--db-path", str(setup.db), "--projects-dir", str(setup.projects), "skills", "--retired"]
    out = subprocess.run(
        [sys.executable, str(script), *args],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
    )
    assert "/gone-for-good" in out.stdout and "/clear" not in out.stdout
