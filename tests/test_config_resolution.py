"""Characterization of config.py's resolution as it stood before A0d (task 1.1).

Projects-dir precedence, each setting's value from a valid config.json, the env overrides, and the
starter file init_config() writes. These pass on the pre-A0d code and must keep passing unchanged.

CONFIG_FILE is computed at import, so it is patched to a tmp path; Path.home() is patched too, for
the default dir and the sibling-dir discovery, and HOME for `~`. No test touches the real config or DB."""

import json
from pathlib import Path

import pytest

from session_index import config

REAL_HOME = Path.home()  # DEFAULTS were computed from this at import

ENV_VARS = ("CLAUDE_CONFIG_DIR", "SESSION_INDEX_PROJECTS", "SESSION_INDEX_DB", "SESSION_INDEX_TOPICS")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A tmp HOME with config.CONFIG_FILE under it (not yet written), the env cleared, the cache reset."""
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))  # expanduser reads HOME
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / ".session-index" / "config.json")
    monkeypatch.setattr(config, "_cached_config", None)
    return tmp_path


def write_config(home: Path, value: object) -> None:
    path = home / ".session-index" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def make_envs(home: Path, *names: str) -> None:
    for name in names:
        (home / name / "projects").mkdir(parents=True)


# --- projects-dir precedence ---------------------------------------------------


def test_projects_dirs_list_from_file(home):
    make_envs(home, ".claude", ".claude-work")
    write_config(home, {"projects_dirs": ["~/a/projects", "", str(home / "b")], "projects_dir": "/ignored"})
    assert config.get_projects_dirs() == [home / "a" / "projects", home / "b"]


def test_empty_projects_dirs_list_gives_no_dirs_and_no_discovery(home, monkeypatch):
    make_envs(home, ".claude", ".claude-work")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude-work"))
    write_config(home, {"projects_dirs": []})
    assert config.get_projects_dirs() == []


def test_projects_dirs_string_is_one_dir(home):
    write_config(home, {"projects_dirs": "~/one/projects"})
    assert config.get_projects_dirs() == [home / "one" / "projects"]


def test_projects_dir_from_file(home, monkeypatch):
    make_envs(home, ".claude", ".claude-work")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude-work"))
    write_config(home, {"projects_dir": "~/single"})
    assert config.get_projects_dirs() == [home / "single"]


def test_session_index_projects_beats_the_file(home, monkeypatch):
    write_config(home, {"projects_dirs": ["/from/file"], "projects_dir": "/also/file"})
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", f"{home / 'x'}::~/y")
    assert config.get_projects_dirs() == [home / "x", home / "y"]


def test_claude_config_dir_when_nothing_configured(home, monkeypatch):
    make_envs(home, ".claude", ".claude-work")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude-work"))
    assert config.get_projects_dirs() == [home / ".claude-work" / "projects"]


def test_discovery_gives_default_then_sorted_siblings(home):
    make_envs(home, ".claude-work", ".claude-bedrock", ".claude-personal")
    (home / ".claude-nodir").mkdir()  # no projects/ inside: not discovered
    assert config.get_projects_dirs() == [
        home / ".claude" / "projects",
        home / ".claude-bedrock" / "projects",
        home / ".claude-personal" / "projects",
        home / ".claude-work" / "projects",
    ]


def test_discovery_with_no_file_and_no_siblings(home):
    assert config.get_projects_dirs() == [home / ".claude" / "projects"]


def test_overrides_argument_beats_everything(home, monkeypatch):
    write_config(home, {"projects_dirs": ["/from/file"]})
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", "/from/env")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/from/claude")
    assert config.get_projects_dirs(overrides=["~/o1", "", "/o2"]) == [home / "o1", Path("/o2")]


# --- each setting from a valid file ----------------------------------------------

FULL_FILE = {
    "projects_dir": "~/p",
    "db_path": "~/db/s.db",
    "topics_dir": "~/topics",
    "clients": ["Acme", "Globex"],
    "default_client": "Internal",
    "project_names": {"-Users-x-repo": "Repo"},
    "idle_gap_minutes": 30,
    "assistant_text_cap_chars": 5000,
    "exclude_projects": ["scratch"],
    "correction_patterns": ["no way"],
    "price_table": {"claude-opus": {"input": 15.0, "output": 75}},
}


def test_each_getter_returns_the_file_value(home):
    write_config(home, FULL_FILE)
    assert config.get_projects_dir() == home / "p"
    assert config.get_db_path() == home / "db" / "s.db"
    assert (home / "db").is_dir()  # get_db_path creates the parent
    assert config.get_topics_dir() == home / "topics"
    assert config.get_clients() == ["Acme", "Globex"]
    assert config.get_default_client() == "Internal"
    assert config.get_project_names() == {"-Users-x-repo": "Repo"}
    assert config.get_idle_gap_minutes() == 30
    assert config.get_assistant_text_cap() == 5000
    assert config.get_exclude_projects() == ["scratch"]
    assert config.get_correction_patterns() == ["no way"]
    assert config.get_price_table() == {"claude-opus": {"input": 15.0, "output": 75}}


def test_getter_arguments_beat_the_file(home):
    write_config(home, FULL_FILE)
    assert config.get_projects_dir("~/arg") == home / "arg"
    assert config.get_db_path(str(home / "argdb" / "x.db")) == home / "argdb" / "x.db"
    assert config.get_topics_dir("/arg/topics") == Path("/arg/topics")


def test_env_vars_beat_the_file(home, monkeypatch):
    write_config(home, FULL_FILE)
    monkeypatch.setenv("SESSION_INDEX_PROJECTS", "~/envp")
    monkeypatch.setenv("SESSION_INDEX_DB", str(home / "envdb" / "e.db"))
    monkeypatch.setenv("SESSION_INDEX_TOPICS", "~/envtopics")
    assert config.get_projects_dir() == home / "envp"
    assert config.get_db_path() == home / "envdb" / "e.db"
    assert config.get_topics_dir() == home / "envtopics"


def test_empty_env_vars_are_ignored(home, monkeypatch):
    write_config(home, FULL_FILE)
    for var in ("SESSION_INDEX_PROJECTS", "SESSION_INDEX_DB", "SESSION_INDEX_TOPICS"):
        monkeypatch.setenv(var, "")
    assert config.get_projects_dir() == home / "p"
    assert config.get_db_path() == home / "db" / "s.db"
    assert config.get_topics_dir() == home / "topics"


def test_null_values_count_as_absent(home):
    write_config(home, dict.fromkeys(FULL_FILE))
    assert config.get_projects_dir() == REAL_HOME / ".claude" / "projects"
    assert config.get_topics_dir() == REAL_HOME / ".claude" / "session-topics"
    assert config.get_clients() == []
    assert config.get_default_client() == "Personal"
    assert config.get_idle_gap_minutes() == 15
    assert config.get_assistant_text_cap() == 200000
    assert config.get_exclude_projects() == []
    assert config.get_price_table() == {}
    assert "i meant" in config.get_correction_patterns()


def test_unknown_keys_are_ignored(home):
    write_config(home, {"no_such_key": [1, 2], "idle_gap_minutes": 20})
    assert config.get_idle_gap_minutes() == 20
    assert config.get_clients() == []


# --- init_config ----------------------------------------------------------------

EXPECTED_STARTER = (
    json.dumps(
        {
            "projects_dir": str(REAL_HOME / ".claude" / "projects"),
            "db_path": str(REAL_HOME / ".session-index" / "sessions.db"),
            "topics_dir": str(REAL_HOME / ".claude" / "session-topics"),
            "clients": [],
            "default_client": "Personal",
            "project_names": {},
            "idle_gap_minutes": 15,
            "assistant_text_cap_chars": 200000,
            "exclude_projects": [],
            "price_table": {},
            "correction_patterns": [
                "i meant",
                "that's not what i",
                "that's not right",
                "that's wrong",
                "not what i asked",
                "you misunderstood",
                "not quite",
                "try again",
                "why did you",
                "didn't work",
            ],
            "archive_dir": str(REAL_HOME / ".session-index" / "archive"),
            "archive_keep_days": None,
            "footprint_bytes_per_token": 2.5,
        },
        indent=2,
    )
    + "\n"
)


def test_init_config_writes_todays_starter_file(home):
    assert config.init_config() is True
    assert (home / ".session-index" / "config.json").read_text() == EXPECTED_STARTER


def test_init_config_keeps_an_existing_file(home):
    write_config(home, {"clients": ["Mine"]})
    assert config.init_config() is False
    assert json.loads((home / ".session-index" / "config.json").read_text()) == {"clients": ["Mine"]}
