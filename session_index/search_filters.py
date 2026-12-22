"""The WHERE clause every session report shares (moved out of `search.py` in A2 group 0): `Filters`, its
whitelisted `CONDITIONS`, the project and period fragments they use, the `--env` helpers, and the `--agents`
`{owner}` fills (`OWNER_FILLS`, moved out of `search.py` in A3 group 0). Callers import
from this module directly.
"""

import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from types import MappingProxyType

try:
    from .sql import SearchSQL
except ImportError:
    from sql import SearchSQL

# `--agents` (A2 D7): each per-session table's {owner} fill, the table itself ("own") or its rows summed per owner
# ("agents"), a child's rows counted as its session's. A row with no session_subagents entry keeps its child key, so
# `sessions` drops it. Shared by the modules whose queries take `--agents`.
OWNER_FILLS = {
    "tools": {
        "own": "session_tools",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.tool_name,"
        " SUM(t.use_count) AS use_count"
        " FROM session_tools t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id"
        " GROUP BY COALESCE(sub.session_id, t.session_id), t.tool_name)",
    },
    "skills": {
        "own": "session_skills",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.skill_name, t.source,"
        " SUM(t.use_count) AS use_count"
        " FROM session_skills t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id"
        " GROUP BY COALESCE(sub.session_id, t.session_id), t.skill_name, t.source)",
    },
    "files": {
        "own": "session_files",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.path, MIN(t.rel_path) AS rel_path,"
        " t.op, SUM(t.count) AS count, MIN(t.first_ts) AS first_ts, MAX(t.last_ts) AS last_ts"
        " FROM session_files t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id"
        " GROUP BY COALESCE(sub.session_id, t.session_id), t.path, t.op)",
    },
    "models": {
        "own": "session_models",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.model,"
        " SUM(t.messages) AS messages, SUM(t.input_tokens) AS input_tokens, SUM(t.output_tokens) AS output_tokens,"
        " SUM(t.cache_creation_input_tokens) AS cache_creation_input_tokens,"
        " SUM(t.cache_read_input_tokens) AS cache_read_input_tokens"
        " FROM session_models t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id"
        " GROUP BY COALESCE(sub.session_id, t.session_id), t.model)",
    },
    # A3 D8: one row per piece, not summed, so `sessions footprint --by` counts pieces.
    "footprint": {
        "own": "session_footprint",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.kind, t.name, t.size"
        " FROM session_footprint t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id)",
    },
    # A4 D8: one row per event.
    "events": {
        "own": "session_events",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.ts, t.kind, t.name"
        " FROM session_events t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id)",
    },
    # A4 D6: one row per hook run and per guardrail hit.
    "hooks": {
        "own": "session_hooks",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.ts, t.hook_name, t.outcome,"
        " t.command, t.message"
        " FROM session_hooks t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id)",
    },
    "guardrails": {
        "own": "session_guardrails",
        "agents": "(SELECT COALESCE(sub.session_id, t.session_id) AS session_id, t.kind, t.hook_name, t.command,"
        " t.followed_by"
        " FROM session_guardrails t LEFT JOIN session_subagents sub ON sub.agent_key = t.session_id)",
    },
}

# A session's last activity: the column every period filter (--week, --month,
# --days) tests, so a long or resumed session counts in any window it was
# active in, not only the one it started in.
LAST_ACTIVE = "COALESCE(s.end_time, s.start_time)"

# Project reports group by project identity (DOMAIN.md, Project), not the
# legacy per-folder project_name, so folders that resolve to one project_id
# land in one bucket. Rows from before project_id fall back to project_name.
# The label is the project's name; without a projects row, the id's last path
# segment (not the full path, which would put home paths in exports); without
# an id, project_name. Queries using PROJECT_LABEL need PROJECT_JOIN.
PROJECT_KEY = "COALESCE(s.project_id, s.project_name)"
_ID_LAST_SEGMENT = "NULLIF(replace(s.project_id, rtrim(s.project_id, replace(s.project_id, '/', '')), ''), '')"
PROJECT_LABEL = f"COALESCE(p.name, {_ID_LAST_SEGMENT}, s.project_name)"
PROJECT_JOIN = "LEFT JOIN projects p ON p.project_id = s.project_id"

# `--project <text>`: a substring of the legacy project_name, the raw folder,
# or the project's name (so a label copied from a report works). The columns
# are COALESCEd to '' and EXISTS is 0 or 1, so the condition is never NULL
# and `NOT` of it is safe (`NULL OR FALSE` would be NULL, dropping the row).
PROJECT_MATCH = (
    "(COALESCE(s.project_name, '') LIKE ? OR COALESCE(s.project, '') LIKE ? OR EXISTS "
    "(SELECT 1 FROM projects pm WHERE pm.project_id = s.project_id AND pm.name LIKE ?))"
)


def project_match_params(text: str) -> list[str]:
    """PROJECT_MATCH's params for `--project <text>`."""
    return [f"%{text}%"] * 3


def _env_dir(path: str) -> str:
    """An environment's config dir from a `source_env` (its `projects` dir)
    or a user-given path: `~` expanded, trailing `/` and `/projects` dropped."""
    p = os.path.expanduser(path).rstrip("/")
    return p[: -len("/projects")] if p.endswith("/projects") else p


def env_name(source_env: str) -> str:
    """The name shown as `env:<name>`: `~/.claude-work/projects` -> `work`,
    `~/.claude/projects` -> `claude`, any other dir -> its last segment."""
    name = _env_dir(source_env).split("/")[-1]
    if name.startswith(".claude-"):
        return name[len(".claude-") :]
    return "claude" if name == ".claude" else name


def env_matches(source_env: str, env: str) -> bool:
    """`--env` rule: a value containing `/` names one directory exactly;
    anything else must equal the env name."""
    if "/" in env:
        return _env_dir(source_env) == _env_dir(env)
    return env_name(source_env) == env


def env_dirs(conn: sqlite3.Connection) -> list[str]:
    """Sorted `source_env` values (projects dirs) that have indexed sessions."""
    rows = conn.execute(SearchSQL.env_dirs).fetchall()
    return sorted(r[0] for r in rows)


def env_names(conn: sqlite3.Connection) -> list[str]:
    """Sorted names of the environments that have indexed sessions."""
    return sorted({env_name(d) for d in env_dirs(conn)})


def env_condition(conn: sqlite3.Connection, env: str) -> tuple[str, list[object]]:
    """SQL condition (and its one param, a JSON array of the matched projects
    dirs) keeping sessions from the environment(s) `env` names. `env` is
    already resolved (see cli._resolve_env): a name, or an absolute config-dir
    path; this does no validation. No match gives `[]`, which keeps nothing."""
    matched = [d for d in env_dirs(conn) if env_matches(d, env)]
    return Filters.CONDITIONS["env"], [json.dumps(matched)]


class Filters:
    """The WHERE clause shared by find(), activity(), cost(), friction(),
    first_tool_audit(), memory_report() and analyzer.analytics(): an AND of
    conditions taken only from CONDITIONS (the whitelist), with every value
    a `?` parameter. Each method adds its condition only when given a value,
    and returns the Filters, so calls chain. `where` fills a template's
    `{where}` slot (sql.Template); pass `params` in the same order.

    Every condition refers only to `s` (sessions), so it compiles in any
    query that has `sessions s` in scope (the slot EXPLAIN test checks this)."""

    CONDITIONS = MappingProxyType(
        {
            "not_automated": "COALESCE(s.is_automated, 0) = 0",
            "client": "s.client LIKE ?",
            "tag": "s.tags LIKE ?",
            "tool": "s.session_id IN (SELECT session_id FROM session_tools WHERE tool_name LIKE ?)",
            "agent": "s.session_id IN (SELECT session_id FROM session_agents WHERE agent_name LIKE ?)",
            "skill": "s.session_id IN (SELECT session_id FROM session_skills WHERE skill_name LIKE ?)",
            "file": (
                "s.session_id IN (SELECT session_id FROM session_files"
                " WHERE path LIKE ? ESCAPE '\\' OR rel_path LIKE ? ESCAPE '\\')"
            ),
            # `find --file --agents` (A2 D7): a child's touch counts as its session's.
            "file_agents": (
                "s.session_id IN (SELECT COALESCE(sub.session_id, f.session_id) FROM session_files f"
                " LEFT JOIN session_subagents sub ON sub.agent_key = f.session_id"
                " WHERE f.path LIKE ? ESCAPE '\\' OR f.rel_path LIKE ? ESCAPE '\\')"
            ),
            "project": PROJECT_MATCH,
            "not_project": f"NOT {PROJECT_MATCH}",
            "project_id": "s.project_id = ?",
            "date": "s.start_time LIKE ?",
            "active_since": f"{LAST_ACTIVE} >= ?",
            "has_compaction": "s.has_compaction = ?",
            "env": "s.source_env IN (SELECT value FROM json_each(?))",
            "branch": "s.git_branch LIKE ?",
        }
    )

    def __init__(self) -> None:
        self._conditions: list[str] = []
        self.params: list[object] = []

    @property
    def where(self) -> str:
        return " AND ".join(self._conditions) or "1=1"

    def copy(self) -> "Filters":
        other = Filters()
        other._conditions = list(self._conditions)
        other.params = list(self.params)
        return other

    def add(self, name: str, *params: object) -> "Filters":
        """Condition `name` (a CONDITIONS key; KeyError otherwise) with one
        param per `?` in it (ValueError otherwise)."""
        fragment = self.CONDITIONS[name]
        if len(params) != fragment.count("?"):
            raise ValueError(f"{name}: {len(params)} params for {fragment.count('?')} placeholders")
        self._conditions.append(fragment)
        self.params.extend(params)
        return self

    def _each(self, name: str, param: object) -> "Filters":
        """`name` with `param` for every `?` in it."""
        return self.add(name, *[param] * self.CONDITIONS[name].count("?"))

    def value(self, name: str, value: object) -> "Filters":
        """`name` with `value` as its param, unless value is None or ''."""
        return self if value is None or value == "" else self.add(name, value)

    def flag(self, name: str, value: bool | None) -> "Filters":
        """`name` with 1 or 0, unless value is None."""
        return self if value is None else self.add(name, 1 if value else 0)

    def like(self, name: str, text: str | None) -> "Filters":
        """`name` with `%text%` (wildcards in text left active), if text."""
        return self._each(name, f"%{text}%") if text else self

    def contains(self, name: str, text: str | None) -> "Filters":
        """`name` with text as a literal substring (for `ESCAPE '\\'`), if text."""
        return self._each(name, like_contains(text)) if text else self

    def prefix(self, name: str, text: str | None) -> "Filters":
        """`name` with `text%`, if text."""
        return self.add(name, f"{text}%") if text else self

    def since(self, cutoff: str | None) -> "Filters":
        """Sessions last active (LAST_ACTIVE) at or after `cutoff`, if given."""
        return self.value("active_since", cutoff)

    def automated(self, include: bool) -> "Filters":
        """Leave automated sessions (N6) out unless `include`."""
        return self if include else self.add("not_automated")

    def env(self, conn: sqlite3.Connection, env: str | None) -> "Filters":
        """Sessions from the environment(s) `env` names (env_condition), if given."""
        return self.add("env", *env_condition(conn, env)[1]) if env else self


def period_cutoff(days: int) -> str:
    """The UTC cutoff for "the last `days` days", comparable with the stored
    UTC (`Z`-suffixed) timestamps."""
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def window_cutoff(week: bool, days: int | None) -> str | None:
    """`--days N` wins, else `--week` means 7, else no window (None)."""
    window = days or (7 if week else None)
    return period_cutoff(window) if window else None


def like_contains(text: str) -> str:
    """A LIKE pattern matching `text` as a literal substring: `%`, `_` and the
    escape character itself are escaped. Pair it with `ESCAPE '\\'`."""
    return "%" + like_literal(text) + "%"


def like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
