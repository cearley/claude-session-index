"""Configuration resolution for claude-session-index.

Priority order:
1. Function arguments (passed directly)
2. Environment variables
3. Config file (~/.session-index/config.json)
4. Sensible defaults
"""

import json
import os
import sys
from dataclasses import replace
from pathlib import Path

try:
    from .records import Config
    from .sql import IndexerSQL
    from .sql import connect as sql_connect
except ImportError:  # script mode: session_index/ itself on sys.path
    from records import Config
    from sql import IndexerSQL
    from sql import connect as sql_connect

DEFAULTS = Config(
    projects_dir=str(Path.home() / ".claude" / "projects"),
    db_path=str(Path.home() / ".session-index" / "sessions.db"),
    topics_dir=str(Path.home() / ".claude" / "session-topics"),
    clients=(),
    default_client="Personal",
    project_names={},
    idle_gap_minutes=15,
    assistant_text_cap_chars=200000,
    exclude_projects=(),
    price_table={},
    # N8: phrases that mark a user turn as correcting Claude. Matched as
    # case-insensitive substrings (curly apostrophes count as straight
    # ones). A short starting point, not exhaustive -- override in config.
    # Left out as too noisy mid-sentence: "actually", "instead", "wrong",
    # "stop", a bare "no".
    correction_patterns=(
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
    ),
    archive_dir=str(Path.home() / ".session-index" / "archive"),
    archive_keep_days=None,
    footprint_bytes_per_token=2.5,
)

CONFIG_FILE = Path.home() / ".session-index" / "config.json"

# Env var -> the Config field it overrides (non-empty values only).
_ENV_FIELDS = {
    "SESSION_INDEX_PROJECTS": "projects_dir",
    "SESSION_INDEX_DB": "db_path",
    "SESSION_INDEX_TOPICS": "topics_dir",
    "SESSION_INDEX_ARCHIVE": "archive_dir",
}

_cached_config: tuple[Config, list[str]] | None = None


def _load_config_file() -> object:
    """The parsed ~/.session-index/config.json, of any JSON type, or {} if there is none.

    Raises OSError, UnicodeDecodeError or json.JSONDecodeError when it can't be read or parsed."""
    if not CONFIG_FILE.exists():
        return {}
    parsed: object = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    return parsed


def _read_config_file() -> tuple[Config, list[str]]:
    """The defaults with the file's usable values applied, and its problems; an unusable file reads as none."""
    try:
        data = _load_config_file()
    except OSError:
        return DEFAULTS, ["ignoring the file: can't read it"]
    except UnicodeDecodeError:
        return DEFAULTS, ["ignoring the file: not valid UTF-8"]
    except (json.JSONDecodeError, RecursionError):
        return DEFAULTS, ["ignoring the file: not valid JSON"]
    return Config.from_json(data, DEFAULTS)


def load_config() -> tuple[Config, list[str]]:
    """Resolve config from the defaults, the file and the env vars, with the file's problems.
    Both are cached together after the first call."""
    global _cached_config
    if _cached_config is None:
        resolved, problems = _read_config_file()
        env = {field: val for var, field in _ENV_FIELDS.items() if (val := os.environ.get(var))}
        _cached_config = (replace(resolved, **env), problems)
    return _cached_config


def get_config() -> Config:
    """The resolved config (load_config's, without the problems)."""
    return load_config()[0]


def report_problems() -> None:
    """Print each config problem to stderr, one line each, naming the file (home shown as ~)."""
    problems = load_config()[1]
    if not problems:
        return
    home, path = str(Path.home()), str(CONFIG_FILE)
    shown = "~" + path[len(home) :] if path.startswith(home + os.sep) else path
    for problem in problems:
        print(f"sessions: {shown}: {problem}", file=sys.stderr)


def get_projects_dirs(overrides: list[str] | None = None) -> list[Path]:
    """Get all configured projects directories as a list of Paths.

    Priority: overrides → SESSION_INDEX_PROJECTS (colon-sep) →
              config.json projects_dirs (list) → config.json projects_dir →
              CLAUDE_CONFIG_DIR/projects →
              ~/.claude/projects + discovered ~/.claude-*/projects
    """
    if overrides:
        return [Path(p).expanduser() for p in overrides if p]

    env_val = os.environ.get("SESSION_INDEX_PROJECTS")
    if env_val:
        return [Path(p).expanduser() for p in env_val.split(":") if p.strip()]

    cfg = get_config()
    if cfg.file_projects_dirs is not None:
        return [Path(p).expanduser() for p in cfg.file_projects_dirs if p]

    if cfg.file_projects_dir is not None:
        return [Path(cfg.file_projects_dir).expanduser()]

    claude_config = os.environ.get("CLAUDE_CONFIG_DIR")
    if claude_config:
        return [(Path(claude_config) / "projects").expanduser()]

    # No explicit config: default env plus any sibling ~/.claude-<name>
    # directories discovered on disk.
    default_dir = Path.home() / ".claude" / "projects"
    discovered = sorted(Path.home().glob(".claude-*/projects"))
    return [default_dir] + discovered


def get_projects_dir(override: str | None = None) -> Path:
    """Get projects directory path (single-dir backward-compat accessor)."""
    if override:
        return Path(override).expanduser()
    return Path(get_config().projects_dir).expanduser()


def get_db_path(override: str | None = None) -> Path:
    """Get database path, creating parent directory if needed."""
    p = Path(override).expanduser() if override else Path(get_config().db_path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_topics_dir(override: str | None = None) -> Path:
    """Get topics directory path."""
    if override:
        return Path(override).expanduser()
    return Path(get_config().topics_dir).expanduser()


def get_archive_dir(override: str | None = None) -> Path:
    """Where the raw archive keeps its copies (A1 D1); created, 0700, by the first copy."""
    return Path(override or get_config().archive_dir).expanduser()


def get_archive_keep_days() -> int | None:
    """Days to keep the copies of a session whose source is gone (A1 D8); None keeps them forever."""
    return get_config().archive_keep_days


def get_footprint_bytes_per_token() -> float:
    """Bytes per estimated token in `sessions footprint` (A3 D7); read when shown, never stored."""
    return get_config().footprint_bytes_per_token


def get_clients() -> list[str]:
    """Get list of known client names (optional — used for auto-detection)."""
    return list(get_config().clients)


def get_default_client() -> str:
    """Fallback `client` label for a session that doesn't match any configured
    client by keyword (F7, fixes B7) -- e.g. your own tooling/non-billable work,
    as opposed to NULL, which (with no `clients` configured at all) means
    client-detection wasn't attempted."""
    return get_config().default_client


def get_assistant_text_cap() -> int:
    """Max chars of Claude's reply text to keep per session in the search index
    (N1, fixes G1). When a session's assistant text exceeds this, the *most recent*
    text is kept -- recent context tends to matter more than the opening of a long
    session."""
    return get_config().assistant_text_cap_chars


def get_idle_gap_minutes() -> int:
    """Gaps between timestamped entries longer than this don't count as active time."""
    return get_config().idle_gap_minutes


def get_exclude_projects() -> list[str]:
    """Project folder/display names to always flag `is_automated` (N6, fixes
    G5) -- e.g. scratch or test repos that would otherwise skew analytics,
    timesheets and `recent`."""
    return list(get_config().exclude_projects)


def get_correction_patterns() -> list[str]:
    """Phrases that make a real user turn count toward a session's
    `corrections` friction signal (N8). A configured list replaces the
    defaults rather than extending them."""
    return list(get_config().correction_patterns)


def get_price_table() -> dict[str, dict[str, float]]:
    """Optional per-model prices for `sessions cost`'s estimated-cost column
    (N4). Empty by default, which disables the column -- token counts and
    cache-hit-rate are still shown. Keys are model names or prefixes (the
    longest matching prefix wins, so "claude-sonnet-5" covers dated
    variants); values are USD per million tokens for any of "input",
    "output", "cache_write", "cache_read" (a missing rate counts as 0)."""
    return dict(get_config().price_table)


def get_project_names() -> dict[str, str]:
    """Get project directory → friendly name mapping.

    If not configured, auto-generates from directory names:
    '-Users-lee-CC-LFI' → 'LFI'
    '-Users-foo-projects-myapp' → 'myapp'
    """
    configured = get_config().project_names
    if configured:
        return dict(configured)

    # Auto-generate from directory names
    mapping = {}
    for projects_dir in get_projects_dirs():
        if not projects_dir.exists():
            continue
        for d in projects_dir.iterdir():
            if d.is_dir():
                name = d.name
                parts = [p for p in name.split("-") if p]
                if parts:
                    friendly = " ".join(parts[-2:]) if len(parts) > 1 else parts[-1]
                    mapping[name] = friendly

    return mapping


def init_config():
    """Create a default config file if one doesn't exist."""
    if CONFIG_FILE.exists():
        return False

    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(DEFAULTS.to_json(), indent=2) + "\n")
    return True


def ensure_indexed(db_path: Path | None = None, projects_dirs: list[Path] | None = None) -> bool:
    """Auto-index on first use if database is empty or missing.

    `projects_dirs` should be the directories the calling command resolved
    (e.g. from --projects-dir); None means the configured/discovered ones.
    Returns True if backfill was triggered.
    """
    if db_path is None:
        db_path = get_db_path()

    needs_backfill = False
    if not db_path.exists():
        needs_backfill = True
    else:
        try:
            conn = sql_connect(db_path)
            has_table = conn.execute(IndexerSQL.has_sessions_table).fetchone()
            if has_table:
                count = conn.execute(IndexerSQL.count_sessions).fetchone()[0]
                needs_backfill = count == 0
            else:
                needs_backfill = True
            conn.close()
        except Exception:
            needs_backfill = True

    if needs_backfill:
        print("\n  First run — indexing all your sessions...")
        print("  (This only happens once.)\n")
        try:
            from session_index.indexer import SessionIndexer
        except ImportError:
            try:
                from .indexer import SessionIndexer
            except ImportError:
                from indexer import SessionIndexer
        indexer = SessionIndexer(db_path=db_path, projects_dirs=projects_dirs)
        indexer.connect()
        indexer.backfill_all()
        indexer.close()
        return True
    return False
