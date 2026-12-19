#!/usr/bin/env python3
"""
Session index — core DB + indexing module.

Indexes all Claude Code sessions into SQLite with FTS5 for fast search.

Usage:
    python3 indexer.py --backfill                    # Index all existing sessions
    python3 indexer.py --incremental                 # Index new/modified sessions
    python3 indexer.py --index <session_id>          # Index single session
    python3 indexer.py --stats                       # Show DB stats
    python3 indexer.py --db-path /tmp/test.db        # Override database path
    python3 indexer.py --projects-dir ~/.claude/projects  # Override projects dir
"""

import glob
import hashlib
import json
import socket
import sqlite3
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import cast

try:
    from . import archive, archive_admin, config, parsing, schema, transcripts
    from .records import DateRange, DbStats, Event, FileTouch, ModelUsage, TextEnum
    from .schema import delete_orphan_projects
    from .search import FULL_SESSION_ID_LEN, AmbiguousSessionId
    from .sql import IndexerSQL
    from .sql import connect as sql_connect
except ImportError:
    import archive
    import archive_admin
    import config
    import parsing
    import schema
    import transcripts
    from records import DateRange, DbStats, Event, FileTouch, ModelUsage, TextEnum
    from schema import delete_orphan_projects
    from search import FULL_SESSION_ID_LEN, AmbiguousSessionId
    from sql import IndexerSQL
    from sql import connect as sql_connect

# Re-exported from parsing.py, the module that now owns it -- bumped whenever
# scan_transcript's output changes in a way existing rows should pick up.
# backfill_all/index_incremental re-parse a row when its stored parser_version is older
# than this, even if the source file's hash hasn't changed (DOMAIN.md invariant 2).
PARSER_VERSION = parsing.PARSER_VERSION


class IndexOutcome(TextEnum):
    """What one file's step in an index pass did; the values are index_incremental's stats keys."""

    INDEXED = "indexed"
    UNCHANGED = "unchanged"
    ERROR = "errors"


def resolve_project_identity(cwd_path: str | None, known_id: str | None = None) -> tuple[str | None, str | None]:
    """Derive a stable project identity from a session's working directory (F5,
    fixes B6/G6). Returns (project_id, display_name) -- project_id is the
    project root's full path, lowercased, so e.g. '/w/Time-Tracking' and
    '/w/time-tracking' collapse to one project while '/a/api' and '/b/api' stay
    two; display_name is the root's last segment with spaces instead of
    hyphens/underscores.

    When cwd exists the root is its enclosing git root, else cwd itself. When
    cwd is gone (repo moved or deleted, DB from another machine) the walk
    can't run, so `known_id` -- the id stored on the session before -- picks
    the root among cwd's ancestors: the one whose path it is, or, for a
    pre-full-path short id, the one whose display name it is. No match leaves
    the root at cwd.
    """
    if not cwd_path:
        return None, None
    path = Path(cwd_path)
    root = _git_root(path) if path.exists() else _hinted_root(path, known_id)
    return str(root).lower(), _display_name(root)


def _display_name(root: Path) -> str:
    """A project root's display name; also, lowercased, the short project_id
    used before full paths."""
    return root.name.replace("-", " ").replace("_", " ").strip() or root.name or str(root)


def _git_root(path: Path) -> Path:
    """The nearest ancestor of `path` (itself included) holding `.git`, else `path`."""
    for current in (path, *path.parents):
        if (current / ".git").exists():
            return current
    return path


def _hinted_root(path: Path, known_id: str | None) -> Path:
    """The ancestor of `path` (itself included) that `known_id` names: by full
    path when it is one, else by display name. `path` when none does. Checked
    outermost first: an old short id came from the git root, which sits above
    any nested folder of the same name (/w/app/packages/app -> /w/app)."""
    if not known_id:
        return path
    for current in (*reversed(path.parents), path):
        key = str(current) if known_id.startswith("/") else _display_name(current)
        if key.lower() == known_id:
            return current
    return path


# Scratch/plugin-test roots, not an insecure-tempfile use (nothing is created
# or opened -- a session's recorded cwd is compared against them).
SCRATCH_DIRS = ("/tmp", "/private/tmp")  # noqa: S108


def _is_under_scratch_dir(cwd: str) -> bool:
    """True when cwd is a scratch root or a path under one (`/tmpfoo` is not)."""
    return any(cwd == root or cwd.startswith(root + "/") for root in SCRATCH_DIRS)


def _prune_projects(conn) -> None:
    """Delete `projects` rows no session references any more, e.g. the
    rows a re-parse moved its sessions off."""
    delete_orphan_projects(conn)
    conn.commit()


def _stored_project_id(conn, session_id: str) -> str | None:
    """The project_id already stored for a session, the hint for
    resolve_project_identity when its cwd is gone."""
    row = conn.execute(IndexerSQL.stored_project_id, (session_id,)).fetchone()
    return row[0] if row else None


def _project_name_map(names: dict) -> dict:
    """config.project_names with path-like keys (project ids) lowercased, so
    an override can be written in the path's natural case."""
    return {k.lower() if k.startswith("/") else k: v for k, v in names.items()}


class SessionIndexer:
    def __init__(
        self,
        db_path: Path | None = None,
        projects_dirs: list[Path] | None = None,
        projects_dir: Path | None = None,
        archive_dir: Path | None = None,
    ):
        self.db_path = db_path or config.get_db_path()
        self.archive_dir = archive_dir or config.get_archive_dir()
        # Accept either projects_dirs (list) or legacy projects_dir (single Path)
        if projects_dirs is not None:
            self.projects_dirs = projects_dirs
        elif projects_dir is not None:
            self.projects_dirs = [projects_dir]
        else:
            self.projects_dirs = config.get_projects_dirs()
        self.project_name_map = _project_name_map(config.get_project_names())
        self.clients = config.get_clients()
        self.default_client = config.get_default_client()
        self.exclude_projects = config.get_exclude_projects()
        self.correction_patterns = config.get_correction_patterns()
        self.conn: sqlite3.Connection | None = None

    # Seconds to wait for another writer before deferring the short-id migration.
    migration_timeout = 5.0

    @property
    def db(self) -> sqlite3.Connection:
        """The open connection; raises if connect() hasn't been called (or close() has)."""
        if self.conn is None:
            raise RuntimeError("SessionIndexer is not connected; call connect() first")
        return self.conn

    def connect(self):
        """Open the DB connection and bring its schema to the latest version."""
        self.conn = sql_connect(self.db_path, wal=True)
        schema.migrate(self.db, schema.MigrationContext(self._resolve_project_display, self.migration_timeout))

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def _file_hash(self, path: Path) -> str:
        """Quick hash based on size + mtime (not content — too slow for backfill)."""
        stat = path.stat()
        return hashlib.md5(f"{stat.st_size}:{stat.st_mtime}".encode(), usedforsecurity=False).hexdigest()

    @staticmethod
    def _is_automated_session(
        context: dict[str, str | None], real_user_turns: int, file_rows: tuple[object, ...], exclude_projects: list[str]
    ) -> bool:
        """True when a session looks automated rather than real interactive
        work (N6, fixes G5): a scratch/plugin-test run, an SDK/headless
        invocation, a near-empty session, or an explicitly excluded project.
        `context` holds cwd/entrypoint/project_dir/project_name -- bundled
        into one dict so this doesn't trip too-many-arguments.

        `entrypoint` was sampled across ~500 real session files (Dec 2026):
        the only two values seen are "cli" and "sdk-cli" -- there's no
        separate marker for `-p`/print mode, so "sdk-cli" is taken to cover
        both, matching the roadmap's "SDK or -p (verify the field)"."""
        cwd = context.get("cwd")
        # Scratch/plugin-test cwd, not an actual insecure-tempfile use (no file
        # is created or opened here -- just a prefix check on an existing path).
        if cwd and _is_under_scratch_dir(cwd):
            return True
        if context.get("entrypoint") == "sdk-cli":
            return True
        if real_user_turns <= 1 and not file_rows:
            return True
        haystack = f"{context.get('project_dir', '')} {context.get('project_name') or ''}".lower()
        return any(excluded.lower() in haystack for excluded in exclude_projects)

    def _resolve_project_display(
        self, cwd: str | None, project_dir: str, known_id: str | None = None
    ) -> tuple[str | None, str | None]:
        """Resolve a session's project identity from its (already-resolved)
        cwd (F5, fixes B6/G6). A config.project_names override -- keyed by
        the raw dir name (back-compat), the full-path project_id, or the
        short lowercased display name that was the project_id before full
        paths (back-compat) -- wins over the cwd-derived display name. Needs
        config, so it stays indexer-side; parsing.py only resolves the cwd
        itself (a pure per-entry tally). `known_id` is the hint
        resolve_project_identity uses when cwd no longer exists."""
        project_id, project_display = resolve_project_identity(cwd, known_id)
        if project_id:
            names = self.project_name_map
            project_display = (
                names.get(project_dir)
                or names.get(project_id)
                or names.get(str(project_display).lower())
                or project_display
            )
        return project_id, project_display

    def _parse_session(self, session_path: Path, source_env: str | None = None) -> dict | None:
        """Parse a session JSONL file into indexable data. Owns one narrow
        `try` around the file I/O itself (a missing/unreadable file is this
        method's problem); a bug in `parsing.scan_transcript`'s single pass
        is not caught here and propagates, so it surfaces as a test/CI
        failure instead of silently dropping the file from the index."""
        session_id = session_path.stem
        project_dir = session_path.parent.name

        try:
            with open(session_path, encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
        except OSError as e:
            print(f"Error parsing {session_id}: {e}", file=sys.stderr)
            return None

        entries = []
        for line in lines:
            try:
                entries.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        facts = parsing.scan_transcript(entries, config.get_idle_gap_minutes(), self.correction_patterns)

        # Detect client from user prompts + file paths in tool calls (config
        # policy, so it stays here rather than in parsing.py).
        client = None
        if self.clients:
            all_text = " ".join(facts.user_prompts[:10]).lower()
            for c in self.clients:
                if c.lower() in all_text:
                    client = c
                    break
            # Also check project name
            if not client:
                project_name = self.project_name_map.get(project_dir, project_dir)
                for c in self.clients:
                    if c.lower() in project_name.lower():
                        client = c
                        break
            # No configured client matched -- this is your own tooling or other
            # non-billable work, not "unknown" (F7, fixes B7).
            if not client:
                client = self.default_client

        project_id, project_display = self._resolve_project_display(
            facts.cwd, project_dir, _stored_project_id(self.db, session_id)
        )
        project_name = self.project_name_map.get(project_dir, project_dir)
        is_automated = self._is_automated_session(
            {
                "cwd": facts.cwd,
                "entrypoint": facts.entrypoint,
                "project_dir": project_dir,
                "project_name": project_name,
            },
            facts.real_user_turns,
            facts.files,
            self.exclude_projects,
        )

        # Build FTS content from user prompts (truncated to avoid huge entries)
        fts_content = "\n".join(facts.user_prompts[:50])
        if len(fts_content) > 100000:
            fts_content = fts_content[:100000]

        # Claude's reply text, excluding tool_use blocks (N1, fixes G1/serves UC1).
        # Unlike user prompts above, truncation keeps the *end* -- the most recent
        # exchanges matter more than the start of a long session.
        assistant_cap = config.get_assistant_text_cap()
        fts_assistant_content = "\n".join(facts.assistant_texts)
        if len(fts_assistant_content) > assistant_cap:
            fts_assistant_content = fts_assistant_content[-assistant_cap:]

        # Compaction summaries, full text (not the 120-char topic preview below).
        fts_summary_content = "\n".join(facts.summaries)

        # Add summaries as bonus topic data
        topic_entries = []
        for summary in facts.summaries:
            topic_entries.append(
                {
                    "topic": summary[:120],
                    "source": "compaction_summary",
                    "captured_at": facts.end_time or datetime.now().isoformat(),
                    "exchange_number": None,
                }
            )

        return {
            "session_id": session_id,
            "project": project_dir,
            "project_name": project_name,
            "title": facts.title,
            "title_display": facts.title_display,
            "tags": facts.tags,
            "client": client,
            "machine": socket.gethostname(),
            "file_path": str(session_path),
            "source_env": source_env,
            "file_size": session_path.stat().st_size,
            "exchange_count": facts.real_user_turns,
            "message_count": facts.message_count,
            "start_time": facts.start_time,
            "end_time": facts.end_time,
            "duration_minutes": facts.duration_minutes,
            "active_minutes": facts.active_minutes,
            "active_days": facts.active_days,
            "activity_by_day": facts.activity_by_day,
            "project_id": project_id,
            "project_display": project_display,
            "cwd": facts.cwd,
            "git_branch": facts.git_branch,
            "cc_version": facts.cc_version,
            "entrypoint": facts.entrypoint,
            "is_automated": 1 if is_automated else 0,
            "interrupts": facts.interrupts,
            "tool_errors": facts.tool_errors,
            "ask_user_questions": facts.ask_user_questions,
            "corrections": facts.corrections,
            "model": facts.model,
            "has_compaction": 1 if facts.has_compaction else 0,
            "compaction_count": facts.compaction_count,
            "parser_version": PARSER_VERSION,
            "file_hash": self._file_hash(session_path),
            "tools": facts.tools,
            "agents": facts.agents,
            "skills": facts.skills,
            "models": facts.models,
            "fts_content": fts_content,
            "fts_assistant_content": fts_assistant_content,
            "fts_summary_content": fts_summary_content,
            "files": facts.files,
            "events": facts.events,
            "topics": topic_entries,
        }

    def index_session(self, session_id: str | None = None, file_path: str | None = None) -> bool:
        """Index a single session. Provide either session_id or file_path."""
        if file_path:
            path = Path(file_path)
        elif session_id:
            # Find the file across all project dirs
            path = self._find_session_file(session_id)
        else:
            return False

        if not path or not path.exists():
            found = transcripts.archived_session(self.db, None if file_path else session_id, self.projects_dirs)
            if found is None:
                print(f"Session file not found: {session_id or file_path}", file=sys.stderr)
                return False
            return self._reparse(found.file_path, found.source_env)

        source_env = None
        for pd in self.projects_dirs:
            if str(path).startswith(str(pd)):
                source_env = str(pd)
                break

        return self._reparse(str(path), source_env)

    def _reparse(self, file_path: str, source_env: str | None) -> bool:
        """Parse and upsert the transcript at file_path, or its archive copy once it's gone (A1 D5, D6)."""
        with transcripts.readable(self.db_path, file_path, self.archive_dir, quiet=True) as path:
            data = self._parse_session(path, source_env=source_env) if path else None
            return data is not None and self._upsert_session({**data, "file_path": file_path})

    def _find_session_file(self, session_id: str) -> Path | None:
        """Find a session file by ID across all configured projects directories.

        An exact `<session_id>.jsonl` wins. Otherwise an ID shorter than 36
        characters is treated as a prefix of the filename stem (a full ID is
        used as given, as in search.resolve_session_id); a prefix matching
        several distinct session IDs raises AmbiguousSessionId."""
        project_dirs = self._project_dirs()
        for project_dir in project_dirs:
            candidate = project_dir / f"{session_id}.jsonl"
            if candidate.exists():
                return candidate
        if len(session_id) >= FULL_SESSION_ID_LEN:
            return None
        prefix_matches: dict[str, Path] = {}
        for project_dir in project_dirs:
            for path in project_dir.glob(f"{glob.escape(session_id)}*.jsonl"):
                prefix_matches.setdefault(path.stem, path)
        if len(prefix_matches) > 1:
            raise AmbiguousSessionId(session_id, sorted(prefix_matches))
        return next(iter(prefix_matches.values()), None)

    def _project_dirs(self) -> list[Path]:
        """Every project folder under the configured projects directories."""
        return [
            project_dir
            for projects_dir in self.projects_dirs
            if projects_dir.exists()
            for project_dir in projects_dir.iterdir()
            if project_dir.is_dir()
        ]

    def _warn_if_env_collision(self, session_id: str, new_source_env: str | None) -> None:
        """Warn (don't block) if session_id already belongs to a different environment.

        session_id is assumed globally unique (DOMAIN.md invariant 1) but nothing
        enforces it. A same-id row previously indexed from a *different* source_env
        is the one cheap, meaningful signal of a real collision — a file move within
        the same environment keeps source_env unchanged, so this won't false-positive
        on routine project renames.
        """
        if not new_source_env:
            return
        existing = self.db.execute(IndexerSQL.session_env_and_path, (session_id,)).fetchone()
        if existing and existing["source_env"] and existing["source_env"] != new_source_env:
            print(
                f"WARNING: session_id {session_id} was previously indexed from "
                f"{existing['source_env']} (file: {existing['file_path']}) and is now "
                f"also seen under {new_source_env}. session_id is assumed unique across "
                "environments; this session_id is not. The newer file will overwrite the "
                "older row.",
                file=sys.stderr,
            )

    def _upsert_project(self, project_id: str | None, name: str | None, now: str) -> None:
        """Insert-or-update the `projects` dimension row for a session's resolved
        project identity (F5, fixes B6/G6). Unlike a session child table, this
        isn't replaced per re-index -- it's a shared row across every session that
        maps to the same project_id, so it's created once and then has its
        name/last_seen kept current (last write wins). A re-index never
        deletes it; `_prune_projects` drops rows no session points at after a
        backfill or incremental pass."""
        if not project_id:
            return
        existing = self.db.execute(IndexerSQL.project_exists, (project_id,)).fetchone()
        if existing:
            self.db.execute(
                IndexerSQL.update_project,
                (name, now, project_id),
            )
        else:
            self.db.execute(
                IndexerSQL.insert_project,
                (project_id, name, now, now),
            )

    def _upsert_session(self, data: dict) -> bool:
        """Insert or update a session in the DB."""
        try:
            self._warn_if_env_collision(data["session_id"], data.get("source_env"))
            now = datetime.now().isoformat()

            self.db.execute(
                IndexerSQL.upsert_session,
                (
                    data["session_id"],
                    data["project"],
                    data["project_name"],
                    data["title"],
                    data["title_display"],
                    data["tags"],
                    data["client"],
                    data["machine"],
                    data["file_path"],
                    data.get("source_env"),
                    data["file_size"],
                    data["exchange_count"],
                    data["message_count"],
                    data["start_time"],
                    data["end_time"],
                    data["duration_minutes"],
                    data["model"],
                    data["has_compaction"],
                    data["compaction_count"],
                    data["active_minutes"],
                    data["active_days"],
                    data["project_id"],
                    data["cwd"],
                    data["git_branch"],
                    data["cc_version"],
                    data["entrypoint"],
                    data["is_automated"],
                    data["interrupts"],
                    data["tool_errors"],
                    data["ask_user_questions"],
                    data["corrections"],
                    data["parser_version"],
                    now,
                    now,
                    data["file_hash"],
                ),
            )

            self._upsert_project(data.get("project_id"), data.get("project_display"), now)

            # Upsert tools
            self.db.execute(IndexerSQL.delete_tools, (data["session_id"],))
            for tool, count in data["tools"].items():
                self.db.execute(
                    IndexerSQL.insert_tool,
                    (data["session_id"], tool, count),
                )

            # Upsert agents
            self.db.execute(IndexerSQL.delete_agents, (data["session_id"],))
            for agent, count in data["agents"].items():
                self.db.execute(
                    IndexerSQL.insert_agent,
                    (data["session_id"], agent, count),
                )

            # Upsert skills (snapshot, like tools/agents -- F2)
            self.db.execute(IndexerSQL.delete_skills, (data["session_id"],))
            for (skill_name, source), count in data["skills"].items():
                self.db.execute(
                    IndexerSQL.insert_skill,
                    (data["session_id"], skill_name, source, count),
                )

            # Upsert models (snapshot, like tools/agents/skills -- F6)
            self.db.execute(IndexerSQL.delete_models, (data["session_id"],))
            for m in cast("tuple[ModelUsage, ...]", data["models"]):
                self.db.execute(
                    IndexerSQL.insert_model,
                    (
                        cast("str", data["session_id"]),
                        m.model,
                        m.messages,
                        m.input_tokens,
                        m.output_tokens,
                        m.cache_creation_input_tokens,
                        m.cache_read_input_tokens,
                    ),
                )

            self._upsert_session_content(data)
            self._upsert_session_files(data)
            self._upsert_session_activity(data)
            self._upsert_session_events(data)

            # Add topics from compaction summaries (don't delete existing hook-captured topics)
            for topic in data["topics"]:
                # Check if this exact topic already exists
                existing = self.db.execute(
                    IndexerSQL.find_topic,
                    (data["session_id"], topic["topic"], topic["source"]),
                ).fetchone()
                if not existing:
                    self.db.execute(
                        IndexerSQL.insert_topic,
                        (
                            data["session_id"],
                            topic["topic"],
                            topic["captured_at"],
                            topic["exchange_number"],
                            topic["source"],
                        ),
                    )

            self.db.commit()
            return True

        except Exception as e:
            print(f"Error upserting {data['session_id']}: {e}", file=sys.stderr)
            self.db.rollback()
            return False

    def _upsert_session_content(self, data: dict) -> None:
        """Upsert the FTS search rows -- one per role present (N1, fixes G1).
        Snapshot lifecycle, same as tools/agents/skills/models."""
        self.db.execute(IndexerSQL.delete_content, (data["session_id"],))
        for role, content in (
            ("user", data["fts_content"]),
            ("assistant", data["fts_assistant_content"]),
            ("summary", data["fts_summary_content"]),
        ):
            if content:
                self.db.execute(
                    IndexerSQL.insert_content,
                    (data["session_id"], role, content),
                )

    def _upsert_session_files(self, data: dict) -> None:
        """Upsert the files-touched rows (N2, fixes G2). Snapshot lifecycle,
        same as tools/agents/skills/models/content."""
        self.db.execute(IndexerSQL.delete_files, (data["session_id"],))
        for f in cast("tuple[FileTouch, ...]", data["files"]):
            self.db.execute(
                IndexerSQL.insert_file,
                (cast("str", data["session_id"]), f.path, f.rel_path, f.op, f.count, f.first_ts, f.last_ts),
            )

    def _upsert_session_activity(self, data: dict) -> None:
        """Upsert the per-local-day active-minutes rows (N5, serves UC3).
        Snapshot lifecycle, same as the other derived per-session tables."""
        self.db.execute(IndexerSQL.delete_activity, (data["session_id"],))
        for local_date, minutes in data["activity_by_day"].items():
            self.db.execute(
                IndexerSQL.insert_activity,
                (data["session_id"], local_date, minutes),
            )

    def _upsert_session_events(self, data: dict) -> None:
        """Upsert the ordered event log (N7). Snapshot lifecycle, same as
        the other derived per-session tables -- every row is rederivable
        from the transcript, unlike hook_* topics."""
        self.db.execute(IndexerSQL.delete_events, (data["session_id"],))
        events = cast("tuple[Event, ...]", data["events"])
        rows = [(cast("str", data["session_id"]), e.seq, e.ts, e.kind.value, e.name, e.detail) for e in events]
        self.db.executemany(IndexerSQL.insert_event, rows)

    def _needs_reparse(self, existing, current_hash: str, force: bool, path: Path) -> bool:
        """True if a session row must be (re)parsed: forced, missing, hash-changed,
        moved, or stamped by an older PARSER_VERSION (DOMAIN.md invariant 2).
        Moved means the recorded file_path is gone and the transcript now sits
        at `path` (a rename keeps size and mtime, so the hash alone misses it).
        A recorded path that still exists is the same file reached another way,
        or a same-id duplicate, so it isn't re-parsed every pass."""
        if force or not existing:
            return True
        if existing["file_hash"] != current_hash or self._was_moved(existing["file_path"], path):
            return True
        stored_version = existing["parser_version"]
        return stored_version is None or stored_version < PARSER_VERSION

    @staticmethod
    def _was_moved(recorded: str | None, path: Path) -> bool:
        return bool(recorded) and recorded != str(path) and not Path(recorded).exists()

    def _session_files(self) -> Iterator[tuple[Path, str]]:
        """Yield (path, source_env) for every transcript under the configured projects dirs."""
        for projects_dir in self.projects_dirs:
            if not projects_dir.exists():
                continue
            for project_dir in projects_dir.iterdir():
                if project_dir.is_dir():
                    for path in project_dir.glob("*.jsonl"):
                        yield path, str(projects_dir)

    def _index_file(self, path: Path, source_env: str, force: bool, existing: sqlite3.Row | None) -> IndexOutcome:
        """The per-file step of a pass: `_needs_reparse`, then parse and upsert."""
        archive.sweep_session(self.db, path, source_env, self.archive_dir)  # failures are retried next pass
        if not self._needs_reparse(existing, self._file_hash(path), force, path):
            return IndexOutcome.UNCHANGED
        data = self._parse_session(path, source_env=source_env)
        if data and self._upsert_session(data):
            return IndexOutcome.INDEXED
        return IndexOutcome.ERROR

    def _rebuild_archived(self, visited: set[str], force: bool, stats: dict[str, int]) -> None:
        """After a pass's walk, rebuild each archived row whose transcript is gone, if forced or parser-stale (D6)."""
        for c in archive.rebuild_candidates(self.db, visited, force):
            stats["indexed" if self._reparse(c.file_path, c.source_env) else "errors"] += 1

    def backfill_all(self, progress_interval: int = 100, force: bool = False) -> dict[str, int]:
        """Index all existing sessions. Returns stats dict.

        force=True re-parses every file regardless of file_hash or parser_version.
        """
        session_files = list(self._session_files())
        stats = {"total": len(session_files), "indexed": 0, "skipped": 0, "errors": 0}
        print(f"Found {stats['total']} session files to index")

        for i, (session_path, source_env) in enumerate(session_files):
            if (i + 1) % progress_interval == 0:
                print(f"  Progress: {i + 1}/{stats['total']} ({stats['indexed']} indexed, {stats['errors']} errors)")
            existing = self.db.execute(IndexerSQL.backfill_existing, (session_path.stem,)).fetchone()
            outcome = self._index_file(session_path, source_env, force, existing)
            # Backfill source_env for sessions that were indexed before this column existed
            if outcome is IndexOutcome.UNCHANGED and existing is not None and existing["source_env"] is None:
                self.db.execute(IndexerSQL.set_source_env, (source_env, session_path.stem))
                self.db.commit()
            stats["skipped" if outcome is IndexOutcome.UNCHANGED else outcome.value] += 1
        self._rebuild_archived({path.stem for path, _ in session_files}, force, stats)
        archive_admin.prune(self.db, self.archive_dir, config.get_archive_keep_days())  # D8: only when set

        _prune_projects(self.db)
        print(
            f"\nBackfill complete: {stats['indexed']} indexed, {stats['skipped']} unchanged, {stats['errors']} errors"
        )
        return stats

    def index_incremental(self, force: bool = False) -> dict[str, int]:
        """Index new or modified sessions since last run."""
        stats = {"checked": 0, "indexed": 0, "unchanged": 0, "errors": 0}
        visited: set[str] = set()
        for session_path, source_env in self._session_files():
            stats["checked"] += 1
            visited.add(session_path.stem)
            existing = self.db.execute(IndexerSQL.incremental_existing, (session_path.stem,)).fetchone()
            stats[self._index_file(session_path, source_env, force, existing).value] += 1
        self._rebuild_archived(visited, force, stats)
        archive_admin.prune(self.db, self.archive_dir, config.get_archive_keep_days())  # D8: only when set

        _prune_projects(self.db)
        return stats

    def get_stats(self) -> DbStats:
        """Get database statistics."""

        def count(query: str) -> int:
            return self.db.execute(query).fetchone()[0]

        row = self.db.execute(IndexerSQL.date_range).fetchone()
        return DbStats(
            total_sessions=count(IndexerSQL.count_sessions),
            total_topics=count(IndexerSQL.count_topics),
            total_tools=count(IndexerSQL.count_tools),
            total_agents=count(IndexerSQL.count_agents),
            by_project={r[0]: r[1] for r in self.db.execute(IndexerSQL.sessions_by_project)},
            by_client={r[0]: r[1] for r in self.db.execute(IndexerSQL.sessions_by_client)},
            top_tools={r[0]: r[1] for r in self.db.execute(IndexerSQL.top_tools)},
            sessions_with_topics=count(IndexerSQL.sessions_with_topics),
            date_range=DateRange(
                earliest=row["earliest"][:10] if row["earliest"] else None,
                latest=row["latest"][:10] if row["latest"] else None,
            ),
        )

    def add_topic(self, session_id: str, topic: str, source: str, exchange_number: int | None = None):
        """Add a topic entry for a session."""
        self.db.execute(
            IndexerSQL.insert_topic,
            (session_id, topic, datetime.now().isoformat(), exchange_number, source),
        )
        self.db.commit()


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Session indexer")
    parser.add_argument("--backfill", action="store_true", help="Index all existing sessions")
    parser.add_argument("--incremental", action="store_true", help="Index new/modified sessions")
    parser.add_argument(
        "--force", action="store_true", help="Re-parse every session regardless of file hash or parser version"
    )
    parser.add_argument("--index", metavar="SESSION_ID", help="Index a single session by ID")
    parser.add_argument("--stats", action="store_true", help="Show DB statistics")
    parser.add_argument("--db-path", metavar="PATH", help="Override database path")
    parser.add_argument("--projects-dir", metavar="PATH", help="Override projects directory")
    args = parser.parse_args()

    db_path = config.get_db_path(override=args.db_path) if args.db_path else None
    projects_dir = config.get_projects_dir(override=args.projects_dir) if args.projects_dir else None

    indexer = SessionIndexer(db_path=db_path, projects_dir=projects_dir)
    indexer.connect()

    try:
        if args.backfill:
            indexer.backfill_all(force=args.force)
        elif args.incremental or args.force:
            stats = indexer.index_incremental(force=args.force)
            print(
                f"Incremental: {stats['indexed']} new/updated, {stats['unchanged']} unchanged, {stats['errors']} errors"
            )
        elif args.index:
            try:
                indexed = indexer.index_session(session_id=args.index)
            except AmbiguousSessionId as err:
                print(err, file=sys.stderr)
                sys.exit(1)
            if indexed:
                print(f"Indexed: {args.index}")
            else:
                print(f"Failed to index: {args.index}", file=sys.stderr)
                sys.exit(1)
        elif args.stats:
            print(json.dumps(indexer.get_stats().to_json(), indent=2))
        else:
            parser.print_help()
    finally:
        indexer.close()


if __name__ == "__main__":
    main()
