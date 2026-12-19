#!/usr/bin/env python3
"""
Session search — importable module.

SessionSearch runs the SQL/FTS5 queries against the session index database;
cli.py is the only CLI built on top of it (the standalone `session-search`
entry point now points at cli.main too -- see pyproject.toml).
"""

import json
import os
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, cast

try:
    from . import config, records
    from .sql import SearchSQL, Template
    from .sql import connect as sql_connect
except ImportError:
    import config
    import records
    from sql import SearchSQL, Template
    from sql import connect as sql_connect

if TYPE_CHECKING:
    from .indexer import SessionIndexer as Indexer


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


def env_dirs(conn) -> list[str]:
    """Sorted `source_env` values (projects dirs) that have indexed sessions."""
    rows = conn.execute(SearchSQL.env_dirs).fetchall()
    return sorted(r[0] for r in rows)


def env_names(conn) -> list[str]:
    """Sorted names of the environments that have indexed sessions."""
    return sorted({env_name(d) for d in env_dirs(conn)})


def env_condition(conn, env: str) -> tuple[str, list]:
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
        self.params: list = []

    @property
    def where(self) -> str:
        return " AND ".join(self._conditions) or "1=1"

    def copy(self) -> "Filters":
        other = Filters()
        other._conditions = list(self._conditions)
        other.params = list(self.params)
        return other

    def add(self, name: str, *params) -> "Filters":
        """Condition `name` (a CONDITIONS key; KeyError otherwise) with one
        param per `?` in it (ValueError otherwise)."""
        fragment = self.CONDITIONS[name]
        if len(params) != fragment.count("?"):
            raise ValueError(f"{name}: {len(params)} params for {fragment.count('?')} placeholders")
        self._conditions.append(fragment)
        self.params.extend(params)
        return self

    def _each(self, name: str, param) -> "Filters":
        """`name` with `param` for every `?` in it."""
        return self.add(name, *[param] * self.CONDITIONS[name].count("?"))

    def value(self, name: str, value) -> "Filters":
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
        return self._each(name, _like_contains(text)) if text else self

    def prefix(self, name: str, text: str | None) -> "Filters":
        """`name` with `text%`, if text."""
        return self.add(name, f"{text}%") if text else self

    def since(self, cutoff: str | None) -> "Filters":
        """Sessions last active (LAST_ACTIVE) at or after `cutoff`, if given."""
        return self.value("active_since", cutoff)

    def automated(self, include: bool) -> "Filters":
        """Leave automated sessions (N6) out unless `include`."""
        return self if include else self.add("not_automated")

    def env(self, conn, env: str | None) -> "Filters":
        """Sessions from the environment(s) `env` names (env_condition), if given."""
        return self.add("env", *env_condition(conn, env)[1]) if env else self


def period_cutoff(days: int) -> str:
    """The UTC cutoff for "the last `days` days", comparable with the stored
    UTC (`Z`-suffixed) timestamps."""
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")


def _window_cutoff(week: bool, days: int | None) -> str | None:
    """`--days N` wins, else `--week` means 7, else no window (None)."""
    window = days or (7 if week else None)
    return period_cutoff(window) if window else None


class AmbiguousSessionId(LookupError):
    """A session-ID prefix matched more than one session."""

    def __init__(self, prefix: str, matches: list[str]):
        self.prefix = prefix
        self.matches = matches
        shown = ", ".join(matches[:5]) + (", ..." if len(matches) > 5 else "")
        super().__init__(f"Ambiguous session ID '{prefix}' matches {len(matches)} sessions: {shown}")


def _like_contains(text: str) -> str:
    """A LIKE pattern matching `text` as a literal substring: `%`, `_` and the
    escape character itself are escaped. Pair it with `ESCAPE '\\'`."""
    return "%" + _like_literal(text) + "%"


def _like_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


FULL_SESSION_ID_LEN = 36  # a UUID; shorter IDs are treated as prefixes


def resolve_session_id(conn: sqlite3.Connection, sid: str) -> str | None:
    """Resolve a possibly-partial session_id (shorter than a UUID's 36 chars)
    to the one indexed session whose ID starts with it, `%`/`_` literal. An
    exact match wins over longer IDs it prefixes. A full-length id is returned
    unchanged, with no existence check. Raises AmbiguousSessionId when the
    prefix matches more than one session."""
    if len(sid) >= FULL_SESSION_ID_LEN:
        return sid
    rows = conn.execute(
        SearchSQL.session_ids_with_prefix,
        (_like_literal(sid) + "%",),
    ).fetchall()
    matches = [r[0] for r in rows]
    if sid in matches:
        return sid
    if len(matches) > 1:
        raise AmbiguousSessionId(sid, matches)
    return matches[0] if matches else None


def _escape_fts_query(query: str) -> str:
    """Escape a user query for FTS5 MATCH safety.

    Wraps each token in double quotes so periods, hyphens, and
    reserved words (AND, OR, NOT, NEAR) are treated as literals.
    If the user already quoted a phrase, leave it intact.
    """
    if not query or not query.strip():
        return ""

    tokens = []
    i = 0
    chars = query.strip()

    while i < len(chars):
        # Skip whitespace
        if chars[i].isspace():
            i += 1
            continue

        # Already-quoted phrase — preserve it verbatim
        if chars[i] == '"':
            end = chars.find('"', i + 1)
            if end == -1:
                # Unterminated quote — wrap the rest as a single token
                tokens.append(f'"{chars[i + 1 :]}"')
                break
            tokens.append(chars[i : end + 1])
            i = end + 1
        else:
            # Unquoted token — collect until next whitespace or quote
            start = i
            while i < len(chars) and not chars[i].isspace() and chars[i] != '"':
                i += 1
            token = chars[start:i]
            tokens.append(f'"{token}"')

    return " ".join(tokens)


_USAGE_SUMS = """
    SUM(sm.input_tokens) AS input_tokens,
    SUM(sm.output_tokens) AS output_tokens,
    SUM(sm.cache_creation_input_tokens) AS cache_creation_input_tokens,
    SUM(sm.cache_read_input_tokens) AS cache_read_input_tokens,
    SUM(sm.input_tokens + sm.output_tokens + sm.cache_creation_input_tokens
        + sm.cache_read_input_tokens) AS total_tokens
"""

# Whitelist maps (A0): a `--by` key -> the fragments it puts in the query's
# slots. sql.Template rejects any other key, and checks that each key fills
# exactly the query's slots. Project buckets group by PROJECT_KEY and are
# labelled with PROJECT_LABEL.

# `sessions activity` (N5): day and/or project, in the order given.
_ACTIVITY_DIMS = {
    "day": {"select_cols": "sa.local_date AS day", "group_by": "sa.local_date", "order_by": "day DESC"},
    "project": {"select_cols": f"{PROJECT_LABEL} AS project", "group_by": PROJECT_KEY, "order_by": "project DESC"},
}
# The local-date bounds that are set (start "from", end "to"); each takes one param.
_ACTIVITY_RANGES = {
    "": "",
    "from": " AND sa.local_date >= ?",
    "to": " AND sa.local_date <= ?",
    "from,to": " AND sa.local_date >= ? AND sa.local_date <= ?",
}
_ACTIVITY = Template(
    SearchSQL.activity,
    fixed={"project_label": PROJECT_LABEL, "project_join": PROJECT_JOIN},
    choices={
        f"{','.join(dims)}|{bounds}": {
            **{slot: ", ".join(_ACTIVITY_DIMS[d][slot] for d in dims) for slot in ("group_by", "order_by")},
            "select_cols": ", ".join(
                _ACTIVITY_DIMS[d]["select_cols"] if d in dims else f"NULL AS {d}" for d in _ACTIVITY_DIMS
            ),
            "date_range": date_range,
        }
        for dims in (("day",), ("project",), ("day", "project"), ("project", "day"))
        for bounds, date_range in _ACTIVITY_RANGES.items()
    },
)

# `sessions cost` (N4). "day" is the session's local start-date:
# session_models has no per-message timestamps, so a session crossing
# midnight attributes all its tokens to the day it started (unlike
# session_activity's exact per-day split -- see DOMAIN.md, Model usage).
_COST_BY = {
    "project": {"select_col": PROJECT_LABEL, "col": PROJECT_KEY, "order_by": "total_tokens DESC"},
    "model": {"select_col": "sm.model", "col": "sm.model", "order_by": "total_tokens DESC"},
    "env": {"select_col": "s.source_env", "col": "s.source_env", "order_by": "total_tokens DESC"},
    "day": {
        "select_col": "date(s.start_time, 'localtime')",
        "col": "date(s.start_time, 'localtime')",
        "order_by": "label DESC",
    },
}
_COST = Template(SearchSQL.cost, fixed={"usage_sums": _USAGE_SUMS, "project_join": PROJECT_JOIN}, choices=_COST_BY)
_COST_PER_MODEL = Template(
    SearchSQL.cost_per_model,
    fixed={"usage_sums": _USAGE_SUMS},
    choices={group: {"col": parts["col"]} for group, parts in _COST_BY.items()},
)

# `sessions friction` (N8). A session with several skills counts once under
# each; a session with none has no skill bucket.
_FRICTION_BY = {
    "project": {
        "select_col": PROJECT_LABEL,
        "col": PROJECT_KEY,
        "skill_join": "",
        "order_by": "session_count DESC, label",
    },
    "skill": {
        "select_col": "sk.skill_name",
        "col": "sk.skill_name",
        "skill_join": (
            "JOIN (SELECT DISTINCT session_id, skill_name FROM session_skills) sk ON sk.session_id = s.session_id"
        ),
        "order_by": "session_count DESC, label",
    },
}
_FRICTION = Template(SearchSQL.friction, fixed={"project_join": PROJECT_JOIN}, choices=_FRICTION_BY)

_FIND = Template(SearchSQL.find_sessions)
_FIRST_TOOL_AUDIT = Template(SearchSQL.first_tool_audit)
_MEMORY_REPORT = Template(SearchSQL.memory_report)


def _model_rates(model: str, price_table: Mapping[str, Mapping[str, float]]) -> Mapping[str, float] | None:
    """Rates for a model: exact or longest-prefix key in the price table."""
    matches = [k for k in price_table if model.startswith(k)]
    return price_table[max(matches, key=len)] if matches else None


def _estimate_cost(row: records.BucketModelUsage, rates: Mapping[str, float]) -> float:
    """USD for one row of token sums, with rates in USD per million tokens."""
    return (
        row.input_tokens * rates.get("input", 0)
        + row.output_tokens * rates.get("output", 0)
        + row.cache_creation_input_tokens * rates.get("cache_write", 0)
        + row.cache_read_input_tokens * rates.get("cache_read", 0)
    ) / 1_000_000


def usage_per_model(conn: sqlite3.Connection, group: str, filters: Filters) -> list[records.BucketModelUsage]:
    """Token sums per (bucket, model) pair under `filters`, bucketed as `sessions cost --by group`."""
    sql = _COST_PER_MODEL.render(filters, group)
    return records.rows_as(records.BucketModelUsage, conn.execute(sql, filters.params))


def estimate_costs(
    per_model_rows: Iterable[records.BucketModelUsage], price_table: Mapping[str, Mapping[str, float]]
) -> tuple[dict[str | None, float], dict[str | None, tuple[str, ...]]]:
    """Price each (bucket, model) pair separately (rates are per model; a bucket can mix models): the USD per
    bucket with a priced model, and per bucket the sorted models that have tokens but no price."""
    costs: dict[str | None, float] = {}
    unpriced: dict[str | None, list[str]] = {}
    for r in per_model_rows:
        rates = _model_rates(r.model, price_table)
        if rates is not None:
            costs[r.bucket] = costs.get(r.bucket, 0.0) + _estimate_cost(r, rates)
        elif r.total_tokens:
            unpriced.setdefault(r.bucket, []).append(r.model)
    return costs, {bucket: tuple(sorted(models)) for bucket, models in unpriced.items()}


def _role_filter(mine: bool, claude: bool) -> str | None:
    """The one role `search` narrows to, or None when neither or both of
    --mine/--claude are given."""
    if mine == claude:
        return None
    return "user" if mine else "assistant"


class SessionSearch:
    def __init__(self, db_path: Path | None = None):
        self.db_path = db_path or config.get_db_path()
        self.conn: sqlite3.Connection | None = None

    @property
    def db(self) -> sqlite3.Connection:
        """The open connection; raises if connect() hasn't been called (or close() has)."""
        if self.conn is None:
            raise RuntimeError("SessionSearch is not connected; call connect() first")
        return self.conn

    def connect(self):
        self.conn = sql_connect(self.db_path)

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def search(
        self, query: str, limit: int = 20, mine: bool = False, claude: bool = False, include_automated: bool = False
    ) -> list[records.SearchHit]:
        """Full-text search across session content.

        By default searches every role (user/assistant/summary -- N1, fixes G1).
        `mine` restricts to the user's own text, `claude` to Claude's replies; both
        can't narrow at once, so if both are set the restriction is dropped (same
        as neither). One result per session: the best-ranked matching role wins,
        and `matched_in` says which role that was. Automated sessions are left
        out unless `include_automated`.
        """
        fts_query = _escape_fts_query(query)
        if not fts_query:
            return []
        role = _role_filter(mine, claude)
        # Overfetch: several roles of the same session can match: only the first
        # (best-ranked) is kept, so the candidate pool must be wider than `limit`.
        params = [fts_query, role, role, 1 if include_automated else 0, limit * 4]

        matches: list[records.ContentMatch] = []
        seen: set[str] = set()
        for match in records.rows_as(records.ContentMatch, self.db.execute(SearchSQL.search_content, params)):
            if match.session_id in seen:
                continue
            seen.add(match.session_id)
            matches.append(match)
            if len(matches) >= limit:
                break

        results: list[records.SearchHit] = []
        for match in matches:
            srow = self.db.execute(
                SearchSQL.search_result_session,
                (match.session_id,),
            ).fetchone()
            if not srow:
                continue
            session = records.row_as(records.SearchSession, srow)
            topics = self._get_topics(session.session_id)
            results.append(
                records.SearchHit(session=session, snippet=match.snippet, matched_in=match.role, topics=topics)
            )
        return results

    def find(
        self,
        client: str | None = None,
        tag: str | None = None,
        tool: str | None = None,
        agent: str | None = None,
        skill: str | None = None,
        file: str | None = None,
        date: str | None = None,
        week: bool = False,
        days: int | None = None,
        project: str | None = None,
        project_id: str | None = None,
        exclude_project: str | None = None,
        has_compaction: bool | None = None,
        env: str | None = None,
        branch: str | None = None,
        include_automated: bool = False,
        limit: int = 20,
    ) -> list[records.FoundSession]:
        """Filter sessions by various criteria."""
        f = (
            Filters()
            .automated(include_automated)
            .like("client", client)
            .like("tag", tag)
            .like("tool", tool)
            .like("agent", agent)
            .like("skill", skill)
            .contains("file", file)
            .like("project", project)
            .value("project_id", project_id)
            .prefix("date", date)
            .since(_window_cutoff(week, days))
            .like("not_project", exclude_project)
            .flag("has_compaction", has_compaction)
            .env(self.db, env)
            .like("branch", branch)
        )
        rows = records.rows_as(records.FindSession, self.db.execute(_FIND.render(f), [*f.params, limit]))
        return [records.FoundSession(session=row, topics=self._get_topics(row.session_id)) for row in rows]

    def resolve_session_prefix(self, sid: str) -> str | None:
        """See `resolve_session_id`: prefix lookup used by every command that
        takes a session ID. Raises AmbiguousSessionId on several matches."""
        return resolve_session_id(self.db, sid)

    def session_header(self, session_id: str) -> records.SessionHeader | None:
        """title_display/start_time/project_name for one session's header
        banner (e.g. `sessions topics`'s box-drawing header)."""
        row = self.db.execute(SearchSQL.session_header, (session_id,)).fetchone()
        return records.row_as(records.SessionHeader, row) if row else None

    def topics(self, session_id: str) -> list[records.TopicEntry]:
        """Get topic timeline for a session."""
        return records.rows_as(records.TopicEntry, self.db.execute(SearchSQL.topic_timeline, (session_id,)))

    def recent(
        self, n: int = 10, env: str | None = None, include_automated: bool = False
    ) -> list[records.FoundSession]:
        """Get N most recent sessions."""
        return self.find(limit=n, env=env, include_automated=include_automated)

    def stats(self) -> records.DbStats | records.StatsUnavailable:
        """Get overall statistics."""
        try:
            from session_index.indexer import SessionIndexer
        except ImportError:
            try:
                from .indexer import SessionIndexer
            except ImportError:
                try:
                    from session_indexer import SessionIndexer
                except ImportError:
                    return records.StatsUnavailable(error="SessionIndexer not available")
        indexer = cast("Indexer", SessionIndexer(self.db_path))  # the last fallback may not resolve
        indexer.conn = self.db
        return indexer.get_stats()

    def sessions_using_tool(self, tool_name: str, limit: int = 20) -> list[records.ToolSession]:
        """Sessions using a tool whose name contains `tool_name`, most uses first."""
        return records.rows_as(
            records.ToolSession, self.db.execute(SearchSQL.sessions_using_tool, (f"%{tool_name}%", limit))
        )

    def top_tools(self, limit: int = 20) -> list[records.ToolTotal]:
        """The most-used tools across all sessions."""
        return records.rows_as(records.ToolTotal, self.db.execute(SearchSQL.top_tools, (limit,)))

    def sessions_using_skill(self, skill_name: str, limit: int = 20) -> list[records.SkillSession]:
        """Sessions using a skill/slash command whose name contains `skill_name`, most uses first."""
        return records.rows_as(
            records.SkillSession, self.db.execute(SearchSQL.sessions_using_skill, (f"%{skill_name}%", limit))
        )

    def top_skills(self, limit: int = 20) -> list[records.SkillTotal]:
        """The most-used skills/slash commands across all sessions."""
        return records.rows_as(records.SkillTotal, self.db.execute(SearchSQL.top_skills, (limit,)))

    def files_in_session(self, session_id: str) -> list[records.SessionFile]:
        """Everything one session touched (N2, fixes G2, serves UC2), whatever
        the session's automated flag."""
        return records.rows_as(records.SessionFile, self.db.execute(SearchSQL.files_in_session, (session_id,)))

    def sessions_touching_path(
        self, path_substring: str | None = None, limit: int = 20, include_automated: bool = False
    ) -> list[records.FileMatch]:
        """Sessions that touched a path containing `path_substring` (every
        path if None), newest first (N2, fixes G2, serves UC2). Automated
        sessions are left out unless `include_automated`."""
        like = _like_contains(path_substring) if path_substring else "%"
        return records.rows_as(
            records.FileMatch,
            self.db.execute(SearchSQL.sessions_touching_path, (like, like, 1 if include_automated else 0, limit)),
        )

    def activity(
        self,
        by: Sequence[records.ActivityDim] = (records.ActivityDim.DAY,),
        start: str | None = None,
        end: str | None = None,
        project: str | None = None,
        project_id: str | None = None,
        client: str | None = None,
        include_automated: bool = False,
        limit: int = 200,
    ) -> list[records.ActivityRow]:
        """Active minutes grouped by local day and/or project (N5, serves
        UC3 -- "what have I been working on"). Each row carries session_ids
        as evidence: the sessions that make up that bucket's total, traceable
        back via `sessions resume`/`sessions context`."""
        dims = dict.fromkeys(c for c in by if c in _ACTIVITY_DIMS)
        f = Filters().like("project", project).value("project_id", project_id).like("client", client)
        f.automated(include_automated)
        bounds = {name: d for name, d in (("from", start), ("to", end)) if d}
        sql = _ACTIVITY.render(f, f"{','.join(dims) or 'day'}|{','.join(bounds)}")
        return records.rows_as(records.ActivityRow, self.db.execute(sql, [*f.params, *bounds.values(), limit]))

    def cost(
        self,
        by: records.CostGrouping = records.CostGrouping.MODEL,
        since: str | None = None,
        include_automated: bool = False,
        price_table: Mapping[str, Mapping[str, float]] | None = None,
        limit: int = 200,
    ) -> list[records.CostLine]:
        """Token usage from session_models grouped by project, model, env or day (N4). Each row carries the
        four usage sums, session_count and cache_hit_rate (cache_read / (cache_read + input), None when both
        are 0). With a non-empty price_table, rows also get estimated_cost (None if none of the bucket's
        models is priced) and unpriced_models; without one, both are None. `since` filters on the session's
        last activity (LAST_ACTIVE)."""
        group = by if by in _COST_BY else records.CostGrouping.MODEL
        f = Filters().since(since).automated(include_automated)
        costs, unpriced = estimate_costs(usage_per_model(self.db, group, f), price_table) if price_table else ({}, {})
        lines: list[records.CostLine] = []
        for r in records.rows_as(records.CostRow, self.db.execute(_COST.render(f, group), [*f.params, limit])):
            denom = r.cache_read_input_tokens + r.input_tokens
            rate = r.cache_read_input_tokens / denom if denom else None
            usd = costs.get(r.group_key)
            missing = unpriced.get(r.group_key, ()) if price_table else None
            lines.append(records.CostLine(row=r, cache_hit_rate=rate, estimated_cost=usd, unpriced_models=missing))
        return lines

    def friction(
        self,
        by: records.FrictionGrouping = records.FrictionGrouping.PROJECT,
        since: str | None = None,
        include_automated: bool = False,
        limit: int = 200,
    ) -> list[records.FrictionRow]:
        """Per project or skill (N8, AC-N8-1): how many sessions had at
        least one interrupt, tool error, AskUserQuestion call and correction
        (`interrupted`, `tool_errored`, `asked_user`, `corrected`), out of
        `session_count`. Skill buckets join through session_skills, so each
        session is counted once per skill it used. Rows not re-parsed since
        N8 (counts still NULL) are left out. `since` filters on the session's
        last activity (LAST_ACTIVE)."""
        group = by if by in _FRICTION_BY else records.FrictionGrouping.PROJECT
        f = Filters().since(since).automated(include_automated)
        return records.rows_as(records.FrictionRow, self.db.execute(_FRICTION.render(f, group), [*f.params, limit]))

    def first_tool_audit(
        self,
        match: str,
        within: int = 10,
        before_edit: bool = False,
        project: str | None = None,
        project_id: str | None = None,
        include_automated: bool = False,
        limit: int = 50,
    ) -> list[records.FirstToolMiss]:
        """Sessions where no tool name matching `match` (substring) appears
        among their first `within` `kind='tool'` events (N7, AC-N7-1).
        `before_edit` narrows that window further to tool calls before the
        session's first file-editing call, and only considers sessions that
        edited something. Sessions with no tool events at all (including
        rows not yet re-parsed since N7) are never listed."""
        f = Filters().like("project", project).value("project_id", project_id).automated(include_automated)
        edited = 1 if before_edit else 0
        cursor = self.db.execute(
            _FIRST_TOOL_AUDIT.render(f),
            [within, _like_contains(match), edited, edited, *f.params, limit],
        )
        return records.rows_as(records.FirstToolMiss, cursor)

    def memory_report(
        self,
        since: str | None = None,
        within: int = 10,
        include_automated: bool = False,
        match: str = "basic-memory",
    ) -> list[records.MemoryUse]:
        """Per-session memory-workflow overhead (N9, AC-N9-1): `tool_calls`
        (`kind='tool'` events), `memory_calls` (those whose name contains
        `match`) and `memory_first_k` (memory calls among the first `within`
        tool calls). One row per session with tool events, most memory calls
        first. `since` filters on the session's last activity (end_time,
        else start_time)."""
        f = Filters().since(since).automated(include_automated)
        pattern = _like_contains(match)
        return records.rows_as(
            records.MemoryUse, self.db.execute(_MEMORY_REPORT.render(f), [pattern, pattern, within, *f.params])
        )

    def latest_compaction_summary(self, session_id: str) -> str | None:
        """The most recent compaction-summary topic for a session, if any
        (N3, serves UC5's "where did we leave off"). Summaries from one parse
        share captured_at; they're inserted in transcript order, so the
        highest id among them is the last one."""
        row = self.db.execute(
            SearchSQL.latest_compaction_summary,
            (session_id,),
        ).fetchone()
        return row["topic"] if row else None

    def _get_topics(self, session_id: str) -> tuple[records.TopicBrief, ...]:
        """Get topics for a session (compact)."""
        return tuple(records.rows_as(records.TopicBrief, self.db.execute(SearchSQL.topics_compact, (session_id,))))
