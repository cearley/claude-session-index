"""Search covers subagent transcripts (A2 D8): a child's match counts as its session's, one card per session, the
card's agent line, `--mine`, and `--context` from the child. The fixture set is tests/fixtures/subagents/ (its README
lists each child); the crowding test builds its rows directly."""

from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import cli
from session_index.indexer import SessionIndexer
from session_index.records import AgentRef
from session_index.search import SessionSearch

FIXTURES = Path(__file__).parent / "fixtures" / "subagents"
PROJECT = "-Users-testuser-work-demo-project"
SESSION = "5ab0c0de-0000-4000-8000-0000000000a2"


@pytest.fixture
def db(indexer: SessionIndexer, projects_root: Path) -> Path:
    shutil.copytree(FIXTURES / PROJECT, projects_root / PROJECT)
    indexer.index_incremental()
    return indexer.db_path


def _search(db: Path, query: str, **kw: bool) -> list[tuple[str, AgentRef | None, str]]:
    searcher = SessionSearch(db_path=db)
    searcher.connect()
    try:
        return [(h.session.session_id, h.agent, h.matched_in) for h in searcher.search(query, **kw)]
    finally:
        searcher.close()


def _cli(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, *args: str) -> str:
    capsys.readouterr()
    monkeypatch.setattr(sys, "argv", ["sessions", "--db-path", str(db), *args])
    cli.main()
    return capsys.readouterr().out


def test_child_only_term_found(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path) -> None:
    # "bugs" is only in a4f0004's (forked skill `review`, task auth.py) prompt and reply.
    ((sid, agent, _),) = _search(db, "bugs")
    assert sid == SESSION
    assert agent == AgentRef(agent_id="a4f0004", agent_type="skill:review", description="auth.py")
    out = _cli(monkeypatch, capsys, db, "search", "bugs")
    card = out.split("◆", 1)[1].splitlines()
    assert "    ↳ in subagent skill:review a4f0004: auth.py" in card
    assert card.index("    ↳ in subagent skill:review a4f0004: auth.py") == 3  # under the snippet line


def test_agent_line_without_type_or_task(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path
) -> None:
    # a9f0009 is unlinked: no type, no description.
    ((_, agent, _),) = _search(db, "changelog")
    assert agent == AgentRef(agent_id="a9f0009", agent_type=None, description=None)
    assert "    ↳ in subagent ? a9f0009\n" in _cli(monkeypatch, capsys, db, "search", "changelog")


def test_session_match_has_no_agent(db: Path) -> None:
    # "entry" is only in the session's own reply.
    assert _search(db, "entry") == [(SESSION, None, "assistant")]


def test_one_card_per_session(db: Path) -> None:
    # "copy" is in the session's prompt and in a5f0005's and aux-writer's; "parser" in the session and a1f0001.
    for term in ("copy", "parser", "Done"):
        assert [sid for sid, _, _ in _search(db, term)] == [SESSION], term
        assert [sid for sid, _, _ in _search(db, term, include_automated=True)] == [SESSION], term


def test_mine_excludes_children(db: Path) -> None:
    assert _search(db, "changelog")  # in a9f0009's prompt (role user) and reply
    assert _search(db, "changelog", mine=True) == []
    assert _search(db, "changelog", mine=True, claude=True) == []  # every role, but still sessions' own text
    assert _search(db, "changelog", claude=True) == [
        (SESSION, AgentRef(agent_id="a9f0009", agent_type=None, description=None), "assistant")
    ]
    # --mine still finds the session's own prompt.
    assert _search(db, "onboarding", mine=True) == [(SESSION, None, "user")]


def test_automated_filter_through_owner(db: Path, indexer: SessionIndexer) -> None:
    indexer.conn.execute("UPDATE sessions SET is_automated = 1 WHERE session_id = ?", (SESSION,))
    indexer.conn.commit()
    assert _search(db, "bugs") == []
    assert [sid for sid, _, _ in _search(db, "bugs", include_automated=True)] == [SESSION]


def test_context_reads_child_transcript(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path
) -> None:
    out = _cli(monkeypatch, capsys, db, "search", "bugs", "--context")
    assert "│ 🧑 Review auth.py for bugs." in out
    assert "│ 🤖 Done: Review auth.py for bugs." in out
    # `sessions context` still reads the session's own transcript, which never says "bugs".
    assert "Review auth.py" not in _cli(monkeypatch, capsys, db, "context", SESSION[:8], "bugs")


def test_context_reads_archived_child(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, projects_root: Path
) -> None:
    shutil.rmtree(projects_root / PROJECT / SESSION)  # the child's source is gone; its archive copy remains
    out = _cli(monkeypatch, capsys, db, "search", "bugs", "--context")
    assert "│ 🧑 Review auth.py for bugs." in out


def _add_content(indexer: SessionIndexer, owner: str, role: str, text: str) -> None:
    indexer.conn.execute(
        "INSERT INTO session_content (session_id, role, content) VALUES (?, ?, ?)", (owner, role, text)
    )
    indexer.conn.commit()


def test_best_match_wins_within_a_session(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    filler = " ".join(f"word{n}" for n in range(40))
    _add_content(indexer, SESSION, "summary", f"quokka {filler}")
    _add_content(indexer, f"{SESSION}/a2f0002", "assistant", "quokka quokka quokka")
    ((_, agent, role),) = _search(db, "quokka")
    assert (agent and agent.agent_id, role) == ("a2f0002", "assistant")
    # And the other way round: the session's own text is the better match.
    _add_content(indexer, SESSION, "assistant", "kiwi kiwi kiwi")
    _add_content(indexer, f"{SESSION}/a2f0002", "user", f"kiwi {filler}")
    assert _search(db, "kiwi") == [(SESSION, None, "assistant")]
    out = _cli(monkeypatch, capsys, db, "search", "quokka")
    assert '    "quokka quokka quokka" (assistant)\n    ↳ in subagent general-purpose a2f0002: Survey the docs\n' in out


def test_child_prompt_tagged_and_task_on_one_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path, indexer: SessionIndexer
) -> None:
    indexer.conn.execute("UPDATE session_subagents SET description = ? WHERE agent_id = 'a4f0004'", ("two\nlines",))
    indexer.conn.execute(
        "DELETE FROM session_content WHERE session_id = ? AND role = 'assistant'", (f"{SESSION}/a4f0004",)
    )
    indexer.conn.commit()
    out = _cli(monkeypatch, capsys, db, "search", "bugs")
    assert '" (prompt)\n    ↳ in subagent skill:review a4f0004: two lines\n' in out


# --- Many children don't crowd out other sessions ---


def _crowded(db: Path) -> None:
    """One session whose 60 children match `zebra` in both roles, three times each (so they rank first), and 20
    other sessions that match it once."""
    conn = sqlite3.connect(db)
    try:
        sids = [f"crowd-{n:02d}" for n in range(21)]
        conn.executemany(
            "INSERT INTO sessions (session_id, file_path, title, indexed_at) VALUES (?, ?, ?, '2026-11-02')",
            [(s, f"/x/{s}.jsonl", s) for s in sids],
        )
        rows = [(s, "user", f"one zebra in {s} among many other words here") for s in sids[1:]]
        for n in range(60):
            key = f"{sids[0]}/a{n:02d}"
            conn.execute(
                "INSERT INTO session_subagents (agent_key, session_id, agent_id, ended, file_path)"
                " VALUES (?, ?, ?, 'finished', ?)",
                (key, sids[0], f"a{n:02d}", f"/x/{key}.jsonl"),
            )
            rows += [(key, role, "zebra zebra zebra") for role in ("user", "assistant")]
        # Orphan content (child keys with no session_subagents row, a session with no sessions row) ranks best of
        # all and must not take a place in the limit.
        rows += [(f"gone-{n:02d}/a00", "user", "zebra zebra zebra zebra") for n in range(30)]
        rows += [(f"gone-{n:02d}", "user", "zebra zebra zebra zebra") for n in range(30)]
        conn.executemany("INSERT INTO session_content (session_id, role, content) VALUES (?, ?, ?)", rows)
        conn.commit()
    finally:
        conn.close()


def test_children_dont_crowd_out_sessions(db: Path) -> None:
    _crowded(db)
    for include_automated in (False, True):
        hits = _search(db, "zebra", include_automated=include_automated)
        assert len(hits) == 20
        assert len({sid for sid, _, _ in hits}) == 20
        assert hits[0][0] == "crowd-00"  # its children's matches rank best


def test_search_in_script_mode(db: Path, tmp_path: Path) -> None:
    script = Path(__file__).parent.parent / "session_index" / "cli.py"
    env = {
        "HOME": str(tmp_path),
        "PATH": "/usr/bin:/bin",
        "SESSION_INDEX_DB": str(db),
        "SESSION_INDEX_ARCHIVE": str(tmp_path / "script-archive"),
        "SESSION_INDEX_PROJECTS": str(tmp_path / "projects"),
        "SESSION_INDEX_TOPICS": str(tmp_path / "topics"),
    }
    out = subprocess.run(
        [sys.executable, str(script), "search", "bugs", "--context"],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr
    assert "↳ in subagent skill:review a4f0004: auth.py" in out.stdout
    assert "Review auth.py for bugs." in out.stdout


def test_search_and_agents_read_a_db_before_step_17(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], db: Path
) -> None:
    """Read paths never migrate, so a DB the indexer hasn't brought to step 17 has no session_subagents."""
    conn = sqlite3.connect(db)
    conn.execute("DROP TABLE session_subagents")
    conn.execute("PRAGMA user_version = 16")
    conn.commit()
    conn.close()
    assert _search(db, "entry") == [(SESSION, None, "assistant")]
    assert _search(db, "onboarding") == [(SESSION, None, "user")]
    out = _cli(monkeypatch, capsys, db, "agents", SESSION[:8])
    assert out.splitlines()[-1] == "No subagents indexed for this session."
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 16
    finally:
        conn.close()
