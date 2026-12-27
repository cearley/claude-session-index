"""The typed, checked config (A0d D5, D6): the configuration spec's scenarios, the checker table, and
who reports problems.

In-process tests patch config.CONFIG_FILE (computed at import) and reset the cache. Subprocess tests
give the child a tmp HOME, a tmp DB and empty projects dirs, with CLAUDE_CONFIG_DIR and SESSION_INDEX_*
cleared from the inherited env. No test touches the real config or DB."""

import dataclasses
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from session_index import config, records
from session_index.indexer import SessionIndexer
from tests.conftest import copy_fixture

REPO = Path(__file__).resolve().parents[1]
REAL_HOME = Path.home()  # DEFAULTS were computed from this at import
SHOWN = "~/.session-index/config.json"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A tmp HOME with config.CONFIG_FILE under it (not yet written), the env cleared, the cache reset."""
    for var in (
        "CLAUDE_CONFIG_DIR",
        "SESSION_INDEX_PROJECTS",
        "SESSION_INDEX_DB",
        "SESSION_INDEX_TOPICS",
    ):
        monkeypatch.delenv(var, raising=False)
    # The archive stays under tmp_path even where a test falls back to the defaults: the env var points there,
    # and DEFAULTS carries the same value so a defaults-only config still compares equal.
    archive = str(tmp_path / "archive")
    monkeypatch.setenv("SESSION_INDEX_ARCHIVE", archive)
    monkeypatch.setattr(config, "DEFAULTS", dataclasses.replace(config.DEFAULTS, archive_dir=archive))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / ".session-index" / "config.json")
    monkeypatch.setattr(config, "_cached_config", None)
    return tmp_path


def write_config(home: Path, text: str | bytes) -> None:
    path = home / ".session-index" / "config.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        path.write_text(text)


def problems() -> list[str]:
    return config.load_config()[1]


# --- the spec's scenarios --------------------------------------------------------


def test_env_overrides_config_file(home, monkeypatch):
    write_config(home, json.dumps({"db_path": str(home / "file.db")}))
    monkeypatch.setenv("SESSION_INDEX_DB", str(home / "env.db"))
    assert config.get_db_path() == home / "env.db"


def test_missing_file_gives_defaults(home):
    assert config.load_config() == (config.DEFAULTS, [])
    assert config.get_projects_dir() == REAL_HOME / ".claude" / "projects"
    assert config.get_topics_dir() == REAL_HOME / ".claude" / "session-topics"
    assert config.get_clients() == []
    assert config.get_default_client() == "Personal"
    assert config.get_project_names() == {}
    assert config.get_idle_gap_minutes() == 15
    assert config.get_assistant_text_cap() == 200000
    assert config.get_exclude_projects() == []
    assert config.get_price_table() == {}
    assert config.get_correction_patterns()[0] == "i meant"
    assert config.get_projects_dirs() == [home / ".claude" / "projects"]
    assert config.get_archive_dir() == home / "archive"  # the fixture's SESSION_INDEX_ARCHIVE
    assert config.get_archive_keep_days() is None


def run_cli(tmp_path: Path, config_text: str | None, *argv: str) -> subprocess.CompletedProcess[str]:
    """`sessions <argv>` in a child with a tmp HOME (holding config_text as its config.json), a tmp DB
    and an empty projects dir."""
    home = tmp_path / "home"
    (home / ".session-index").mkdir(parents=True)
    if config_text is not None:
        (home / ".session-index" / "config.json").write_text(config_text)
    projects = tmp_path / "projects"
    projects.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR" and not k.startswith("SESSION_INDEX_")}
    env["PYTHONPATH"] = str(REPO)  # the checkout, not whatever session_index is installed
    env |= {"HOME": str(home), "SESSION_INDEX_PROJECTS": str(projects), "SESSION_INDEX_DB": str(tmp_path / "s.db")}
    return subprocess.run(
        [sys.executable, "-m", "session_index.cli", *argv],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )


def test_non_object_file_reads_as_absent(tmp_path):
    out = run_cli(tmp_path, "[]", "stats")
    assert out.returncode == 0, out.stderr
    assert out.stderr.splitlines() == [f"sessions: {SHOWN}: ignoring the file: expected a JSON object"]
    assert "Database overview" in out.stdout


def test_invalid_json_file_reads_as_absent(tmp_path):
    out = run_cli(tmp_path, '{"clients": ["Acme"],}', "stats")
    assert out.returncode == 0, out.stderr
    assert out.stderr.splitlines() == [f"sessions: {SHOWN}: ignoring the file: not valid JSON"]
    assert "Database overview" in out.stdout


def test_wrongly_typed_values_fall_back_with_a_warning(home, tmp_path):
    bad = '{"clients": "Acme", "idle_gap_minutes": "15", "projects_dir": 5}'
    (home / ".claude-work" / "projects").mkdir(parents=True)
    write_config(home, bad)
    assert config.get_clients() == []
    assert config.get_idle_gap_minutes() == 15
    assert config.get_projects_dir() == REAL_HOME / ".claude" / "projects"
    assert config.get_projects_dirs() == [home / ".claude" / "projects", home / ".claude-work" / "projects"]

    cli_dir = tmp_path / "cli"
    cli_dir.mkdir()
    out = run_cli(cli_dir, bad, "stats")
    assert out.returncode == 0, out.stderr
    assert out.stderr.splitlines() == [
        f'sessions: {SHOWN}: ignoring "clients": expected a list of strings',
        f'sessions: {SHOWN}: ignoring "idle_gap_minutes": expected an integer',
        f'sessions: {SHOWN}: ignoring "projects_dir": expected a string',
    ]


@pytest.mark.parametrize("value", [15.5, True], ids=["fraction", "bool"])
def test_integer_setting_rejects_fraction_and_bool(home, capsys, value):
    write_config(home, json.dumps({"idle_gap_minutes": value}))
    assert config.get_idle_gap_minutes() == 15
    config.report_problems()
    err = capsys.readouterr().err.splitlines()
    assert err == [f'sessions: {SHOWN}: ignoring "idle_gap_minutes": expected an integer']


@pytest.mark.parametrize("config_text", ["[]", '{"idle_gap_minutes": "15"}'], ids=["not-an-object", "wrong-type"])
def test_hook_is_silent_about_config_problems(tmp_path, config_text):
    home = tmp_path / "home"
    (home / ".session-index").mkdir(parents=True)
    (home / ".session-index" / "config.json").write_text(config_text)
    project = tmp_path / "projects" / "-Users-testuser-work-demo-project"
    project.mkdir(parents=True)
    copy_fixture("noise-session", project)
    db = tmp_path / "s.db"
    idx = SessionIndexer(db_path=db, projects_dirs=[project.parent])
    idx.connect()  # the schema, as after a first run
    idx.close()
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR" and not k.startswith("SESSION_INDEX_")}
    env["PYTHONPATH"] = str(REPO)  # the checkout, not whatever session_index is installed
    env |= {
        "HOME": str(home),
        "SESSION_INDEX_PROJECTS": str(project.parent),
        "SESSION_INDEX_DB": str(db),
        "SESSION_INDEX_TOPICS": str(tmp_path / "topics"),
    }
    out = subprocess.run(
        [sys.executable, "-m", "session_index.topic_capture", "SessionEnd"],
        input=json.dumps({"session_id": "noise-session"}),
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    assert (out.stdout, out.stderr) == ("", "")
    with sqlite3.connect(db) as conn:  # the re-index ran with the defaults
        assert conn.execute("SELECT count(*) FROM sessions WHERE session_id = 'noise-session'").fetchone() == (1,)


# --- the file ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"\xff\xfe{}", "ignoring the file: not valid UTF-8"),
        (b"5", "ignoring the file: expected a JSON object"),
        (b'"text"', "ignoring the file: expected a JSON object"),
        (b"{nope", "ignoring the file: not valid JSON"),
    ],
    ids=["non-utf8", "number", "string", "invalid"],
)
def test_unusable_file_reads_as_absent_with_one_problem(home, content, problem):
    write_config(home, content)
    assert config.load_config() == (config.DEFAULTS, [problem])


@pytest.mark.usefixtures("home")
def test_unreadable_file_reads_as_absent(monkeypatch):
    def unreadable() -> object:
        raise PermissionError("denied")

    monkeypatch.setattr(config, "_load_config_file", unreadable)
    assert config.load_config() == (config.DEFAULTS, ["ignoring the file: can't read it"])


def test_null_and_unknown_keys_are_silent(home):
    write_config(home, json.dumps({"clients": None, "projects_dirs": None, "projects_dir": None, "nope": 5}))
    (home / ".claude-work" / "projects").mkdir(parents=True)
    assert problems() == []
    assert config.get_clients() == []
    assert config.get_projects_dirs() == [home / ".claude" / "projects", home / ".claude-work" / "projects"]


def test_valid_config_reports_nothing(home, capsys):
    write_config(
        home,
        json.dumps(
            {
                "clients": ["Acme"],
                "project_names": {"a": "A"},
                "price_table": {"m": {"input": 3, "output": 1.5}},
                "projects_dirs": ["~/p"],
            }
        ),
    )
    config.report_problems()
    assert capsys.readouterr() == ("", "")


def test_wrong_file_value_is_reported_even_when_env_overrides_it(home, monkeypatch):
    write_config(home, json.dumps({"db_path": 5}))
    monkeypatch.setenv("SESSION_INDEX_DB", str(home / "env.db"))
    assert config.get_db_path() == home / "env.db"
    assert problems() == ['ignoring "db_path": expected a string']


def test_a_price_given_as_an_int_stays_an_int(home):
    write_config(home, json.dumps({"price_table": {"m": {"input": 3, "output": 1.5}}}))
    rates = config.get_price_table()["m"]
    assert (rates, type(rates["input"]), type(rates["output"])) == ({"input": 3, "output": 1.5}, int, float)


def test_wrongly_typed_projects_dirs_leaves_discovery_to_apply(home):
    write_config(home, json.dumps({"projects_dirs": ["~/a", 5], "projects_dir": "~/single"}))
    assert config.get_projects_dirs() == [home / "single"]
    assert problems() == ['ignoring "projects_dirs": expected a string or a list of strings']


def test_problems_are_cached_with_the_config(home):
    write_config(home, json.dumps({"clients": 5}))
    first = config.load_config()
    write_config(home, "{}")
    assert config.load_config() is first


# --- the checker table -------------------------------------------------------------

# (key, a value it accepts, the field value that gives, a value it rejects, the expected type)
CHECKS = [
    ("projects_dir", "~/p", "~/p", ["~/p"], "a string"),
    ("db_path", "x.db", "x.db", 1, "a string"),
    ("topics_dir", "t", "t", {}, "a string"),
    ("default_client", "Me", "Me", False, "a string"),
    ("clients", ["a", "b"], ("a", "b"), ["a", 5], "a list of strings"),
    ("clients", [], (), "Acme", "a list of strings"),
    ("exclude_projects", ["s"], ("s",), [None], "a list of strings"),
    ("correction_patterns", ["x"], ("x",), {"x": "y"}, "a list of strings"),
    ("project_names", {"d": "D"}, {"d": "D"}, {"d": 1}, "an object of strings"),
    ("project_names", {}, {}, ["d"], "an object of strings"),
    ("idle_gap_minutes", 0, 0, 15.5, "an integer"),
    ("idle_gap_minutes", 30, 30, True, "an integer"),
    ("assistant_text_cap_chars", 10, 10, "10", "an integer"),
    ("price_table", {"m": {"input": 1}}, {"m": {"input": 1}}, {"m": {"input": "3"}}, "an object of objects of numbers"),
    ("price_table", {"m": {}}, {"m": {}}, {"m": {"input": True}}, "an object of objects of numbers"),
    ("price_table", {}, {}, {"m": 3}, "an object of objects of numbers"),
    ("archive_dir", "~/a", "~/a", 5, "a string"),
    ("archive_keep_days", 30, 30, "30", "an integer of 1 or more"),
    ("archive_keep_days", 1, 1, 2.5, "an integer of 1 or more"),
    ("footprint_bytes_per_token", 2.15, 2.15, "2.5", "a number greater than 0"),
    ("footprint_bytes_per_token", 3, 3.0, -1, "a number greater than 0"),
]
FILE_CHECKS = [
    ("projects_dirs", ["a", "b"], ("a", "b"), ["a", 5], "a string or a list of strings"),
    ("projects_dirs", "a", ("a",), 5, "a string or a list of strings"),
    ("projects_dirs", [], (), {"a": "b"}, "a string or a list of strings"),
]


def _ids(cases: list[tuple[object, ...]]) -> list[str]:
    return [f"{c[0]}-{i}" for i, c in enumerate(cases)]


@pytest.mark.parametrize(("key", "good", "field_value", "bad", "expected"), CHECKS, ids=_ids(CHECKS))
def test_checker_accepts_and_rejects(key, good, field_value, bad, expected):
    cfg, found = records.Config.from_json({key: good}, config.DEFAULTS)
    assert (getattr(cfg, key), found) == (field_value, [])
    cfg, found = records.Config.from_json({key: bad}, config.DEFAULTS)
    assert (cfg, found) == (config.DEFAULTS, [f'ignoring "{key}": expected {expected}'])


@pytest.mark.parametrize(("key", "good", "field_value", "bad", "expected"), FILE_CHECKS, ids=_ids(FILE_CHECKS))
def test_projects_dirs_checker(key, good, field_value, bad, expected):
    cfg, found = records.Config.from_json({key: good}, config.DEFAULTS)
    assert (cfg.file_projects_dirs, found) == (field_value, [])
    cfg, found = records.Config.from_json({key: bad}, config.DEFAULTS)
    assert (cfg, found) == (config.DEFAULTS, [f'ignoring "{key}": expected {expected}'])


def test_projects_dir_sets_the_file_value_and_the_setting():
    cfg, _ = records.Config.from_json({"projects_dir": "~/p"}, config.DEFAULTS)
    assert (cfg.projects_dir, cfg.file_projects_dir, cfg.file_projects_dirs) == ("~/p", "~/p", None)
    assert (config.DEFAULTS.file_projects_dir, config.DEFAULTS.file_projects_dirs) == (None, None)


def test_every_setting_has_a_checker():
    checked = {c[0] for c in CHECKS}
    assert checked == set(config.DEFAULTS.to_json())


def test_to_json_keeps_todays_keys_in_order_with_lists():
    out = config.DEFAULTS.to_json()
    assert list(out) == [
        "projects_dir",
        "db_path",
        "topics_dir",
        "clients",
        "default_client",
        "project_names",
        "idle_gap_minutes",
        "assistant_text_cap_chars",
        "exclude_projects",
        "price_table",
        "correction_patterns",
        "archive_dir",
        "archive_keep_days",
        "footprint_bytes_per_token",
    ]
    assert (out["clients"], out["exclude_projects"], type(out["correction_patterns"])) == ([], [], list)


def test_config_is_frozen():
    assert dataclasses.is_dataclass(config.DEFAULTS)
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.DEFAULTS.clients = ("x",)  # type: ignore[misc]


def test_empty_projects_dirs_string_gives_no_dirs(home):
    # Was [Path("")] (the cwd): a single string is a 1-tuple and goes through the same empty-entry filter as a list.
    write_config(home, json.dumps({"projects_dirs": ""}))
    assert config.get_projects_dirs() == []


def test_deeply_nested_file_reads_as_absent(home):
    write_config(home, "[" * 100_000)
    assert config.load_config() == (config.DEFAULTS, ["ignoring the file: not valid JSON"])


def test_map_getters_return_copies(home):
    write_config(home, json.dumps({"project_names": {"a": "A"}, "price_table": {"m": {"input": 3}}}))
    config.get_project_names()["b"] = "B"
    config.get_price_table()["n"] = {}
    assert config.get_project_names() == {"a": "A"}
    assert config.get_price_table() == {"m": {"input": 3}}


# --- the archive's settings (A1 D4) ---------------------------------------------------


def test_archive_dir_from_the_file_and_the_env(home, monkeypatch):
    monkeypatch.delenv("SESSION_INDEX_ARCHIVE")
    write_config(home, json.dumps({"archive_dir": "~/kept", "archive_keep_days": 30}))
    assert config.get_archive_dir() == home / "kept"
    assert config.get_archive_keep_days() == 30
    monkeypatch.setenv("SESSION_INDEX_ARCHIVE", str(home / "from-env"))
    monkeypatch.setattr(config, "_cached_config", None)
    assert config.get_archive_dir() == home / "from-env"
    assert problems() == []


def test_wrongly_typed_archive_dir_falls_back(home):
    write_config(home, json.dumps({"archive_dir": ["~/a"]}))
    assert config.get_archive_dir() == home / "archive"  # the default (here, the fixture's env value)
    assert problems() == ['ignoring "archive_dir": expected a string']


@pytest.mark.parametrize("value", [0, -1, True, "30"], ids=["zero", "negative", "bool", "string"])
def test_keep_days_rejects_zero_negative_and_bool(home, capsys, value):
    write_config(home, json.dumps({"archive_keep_days": value}))
    assert config.get_archive_keep_days() is None  # keep forever
    config.report_problems()
    err = capsys.readouterr().err.splitlines()
    assert err == [f'sessions: {SHOWN}: ignoring "archive_keep_days": expected an integer of 1 or more']


@pytest.mark.parametrize(
    "value", ["0", "-1", "true", '"2.5"', "Infinity"], ids=["zero", "negative", "bool", "string", "inf"]
)
def test_bad_footprint_ratio_ignored(home, capsys, value):
    write_config(home, f'{{"footprint_bytes_per_token": {value}}}')
    assert config.get_footprint_bytes_per_token() == 2.5
    config.report_problems()
    err = capsys.readouterr().err.splitlines()
    assert err == [f'sessions: {SHOWN}: ignoring "footprint_bytes_per_token": expected a number greater than 0']


def test_footprint_ratio_from_the_file(home):
    write_config(home, json.dumps({"footprint_bytes_per_token": 2.15}))
    assert config.get_footprint_bytes_per_token() == 2.15


def test_whole_footprint_ratio_reads_as_a_float(home):
    write_config(home, json.dumps({"footprint_bytes_per_token": 3}))
    assert type(config.get_footprint_bytes_per_token()) is float


def test_archive_dir_defaults_beside_the_db():
    assert config.DEFAULTS.archive_dir == str(REAL_HOME / ".session-index" / "archive")
    assert config.DEFAULTS.archive_keep_days is None
