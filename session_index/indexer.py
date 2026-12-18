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
from datetime import datetime
from pathlib import Path

try:
    from . import config, parsing
    from .search import FULL_SESSION_ID_LEN, AmbiguousSessionId
except ImportError:
    import config
    import parsing
    from search import FULL_SESSION_ID_LEN, AmbiguousSessionId

# Re-exported from parsing.py, the module that now owns it -- bumped whenever
# scan_transcript's output changes in a way existing rows should pick up.
# backfill_all/index_incremental re-parse a row when its stored parser_version is older
# than this, even if the source file's hash hasn't changed (DOMAIN.md invariant 2).
PARSER_VERSION = parsing.PARSER_VERSION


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


def _try_migrate_short_project_ids(conn: sqlite3.Connection, resolve, timeout: float) -> None:
    """Run the one-time short-id migration unless another writer holds the
    lock past `timeout` seconds; it is atomic, so it rolls back and runs on a
    later connect."""
    conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
    try:
        _migrate_short_project_ids(conn, resolve)
    except sqlite3.OperationalError as e:
        if "locked" not in str(e):
            raise
        conn.rollback()
    finally:
        conn.execute("PRAGMA busy_timeout=5000")


# Scratch/plugin-test roots, not an insecure-tempfile use (nothing is created
# or opened -- a session's recorded cwd is compared against them).
SCRATCH_DIRS = ("/tmp", "/private/tmp")  # noqa: S108


def _is_under_scratch_dir(cwd: str) -> bool:
    """True when cwd is a scratch root or a path under one (`/tmpfoo` is not)."""
    return any(cwd == root or cwd.startswith(root + "/") for root in SCRATCH_DIRS)


def _prune_projects(conn) -> None:
    """Delete `projects` rows no session references any more, e.g. the
    short-id rows a migration or re-parse moved its sessions off."""
    conn.execute(
        "DELETE FROM projects WHERE project_id NOT IN (SELECT project_id FROM sessions WHERE project_id IS NOT NULL)"
    )
    conn.commit()


def _stored_project_id(conn, session_id: str) -> str | None:
    """The project_id already stored for a session, the hint for
    resolve_project_identity when its cwd is gone."""
    row = conn.execute("SELECT project_id FROM sessions WHERE session_id=?", (session_id,)).fetchone()
    return row[0] if row else None


_SHORT_ID_ROWS = "FROM sessions WHERE project_id IS NOT NULL AND project_id NOT LIKE '/%' AND cwd IS NOT NULL"


def _migrate_short_project_ids(conn, resolve) -> None:
    """One-time, transcript-free move of rows still on a pre-full-path short
    project_id (including frozen rows whose transcript is gone): recompute the
    id from the stored cwd with the short id as hint, upsert the projects rows
    (first_seen = their sessions' earliest start), then prune. `resolve` is
    SessionIndexer._resolve_project_display. A no-op after the first run."""
    if not conn.execute(f"SELECT 1 {_SHORT_ID_ROWS} LIMIT 1").fetchone():  # noqa: S608 -- constant SQL
        return
    rows = conn.execute(f"SELECT session_id, cwd, project, project_id {_SHORT_ID_ROWS}").fetchall()  # noqa: S608
    now = datetime.now().isoformat()
    for r in rows:
        project_id, name = resolve(r["cwd"], r["project"], r["project_id"])
        conn.execute("UPDATE sessions SET project_id=? WHERE session_id=?", (project_id, r["session_id"]))
        conn.execute(
            """INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES (?, ?, ?, ?)
               ON CONFLICT(project_id) DO UPDATE SET name=excluded.name""",
            (project_id, name, now, now),
        )
        conn.execute(
            """UPDATE projects SET first_seen =
                   (SELECT MIN(start_time) FROM sessions WHERE sessions.project_id = projects.project_id)
               WHERE project_id = ?""",
            (project_id,),
        )
    _prune_projects(conn)


def _project_name_map(names: dict) -> dict:
    """config.project_names with path-like keys (project ids) lowercased, so
    an override can be written in the path's natural case."""
    return {k.lower() if k.startswith("/") else k: v for k, v in names.items()}


class SessionIndexer:
    def __init__(self, db_path: Path = None, projects_dirs: list[Path] = None, projects_dir: Path = None):
        self.db_path = db_path or config.get_db_path()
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
        self.conn = None

    # Seconds to wait for another writer before deferring the short-id migration.
    migration_timeout = 5.0

    def connect(self):
        """Open DB connection and ensure schema exists."""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._create_schema()
        _try_migrate_short_project_ids(self.conn, self._resolve_project_display, self.migration_timeout)

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def _create_schema(self):
        """Create tables if they don't exist."""
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                project TEXT,
                project_name TEXT,
                title TEXT,
                title_display TEXT,
                tags TEXT,
                client TEXT,
                machine TEXT,
                file_path TEXT NOT NULL,
                file_size INTEGER,
                exchange_count INTEGER DEFAULT 0,
                message_count INTEGER DEFAULT 0,
                start_time TEXT,
                end_time TEXT,
                duration_minutes INTEGER,
                model TEXT,
                has_compaction INTEGER DEFAULT 0,
                compaction_count INTEGER DEFAULT 0,
                active_minutes INTEGER,
                active_days INTEGER,
                project_id TEXT,
                cwd TEXT,
                git_branch TEXT,
                cc_version TEXT,
                entrypoint TEXT,
                is_automated INTEGER DEFAULT 0,
                interrupts INTEGER,
                tool_errors INTEGER,
                ask_user_questions INTEGER,
                corrections INTEGER,
                parser_version INTEGER,
                indexed_at TEXT NOT NULL,
                last_modified TEXT,
                file_hash TEXT
            );

            CREATE TABLE IF NOT EXISTS projects (
                project_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                first_seen TEXT,
                last_seen TEXT
            );

            CREATE TABLE IF NOT EXISTS session_topics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                topic TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                exchange_number INTEGER,
                source TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_tools (
                session_id TEXT NOT NULL,
                tool_name TEXT NOT NULL,
                use_count INTEGER DEFAULT 0,
                PRIMARY KEY (session_id, tool_name),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_agents (
                session_id TEXT NOT NULL,
                agent_name TEXT NOT NULL,
                invocation_count INTEGER DEFAULT 0,
                PRIMARY KEY (session_id, agent_name),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_skills (
                session_id TEXT NOT NULL,
                skill_name TEXT NOT NULL,
                source TEXT NOT NULL,
                use_count INTEGER DEFAULT 0,
                PRIMARY KEY (session_id, skill_name, source),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_models (
                session_id TEXT NOT NULL,
                model TEXT NOT NULL,
                messages INTEGER DEFAULT 0,
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                cache_creation_input_tokens INTEGER DEFAULT 0,
                cache_read_input_tokens INTEGER DEFAULT 0,
                PRIMARY KEY (session_id, model),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_files (
                session_id TEXT NOT NULL,
                path TEXT NOT NULL,
                rel_path TEXT,
                op TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                first_ts TEXT,
                last_ts TEXT,
                PRIMARY KEY (session_id, path, op),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_activity (
                session_id TEXT NOT NULL,
                local_date TEXT NOT NULL,
                active_minutes INTEGER DEFAULT 0,
                PRIMARY KEY (session_id, local_date),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_events (
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                ts TEXT,
                kind TEXT NOT NULL,
                name TEXT,
                detail TEXT,
                PRIMARY KEY (session_id, seq),
                FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_activity_date ON session_activity(local_date);
            CREATE INDEX IF NOT EXISTS idx_events_kind_name ON session_events(kind, name);
            CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project);
            CREATE INDEX IF NOT EXISTS idx_sessions_client ON sessions(client);
            CREATE INDEX IF NOT EXISTS idx_sessions_start ON sessions(start_time);
            CREATE INDEX IF NOT EXISTS idx_topics_session ON session_topics(session_id);
            CREATE INDEX IF NOT EXISTS idx_topics_source ON session_topics(source);
            CREATE INDEX IF NOT EXISTS idx_files_path ON session_files(path);
            CREATE INDEX IF NOT EXISTS idx_files_rel_path ON session_files(rel_path);
        """)

        self._ensure_session_content_table()

        self.conn.commit()

        # Add source_env column if not present (safe migration for existing DBs)
        existing_cols = [r[1] for r in self.conn.execute("PRAGMA table_info(sessions)")]
        if "source_env" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN source_env TEXT")
            self.conn.commit()
        if "parser_version" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN parser_version INTEGER")
            self.conn.commit()
        if "compaction_count" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN compaction_count INTEGER DEFAULT 0")
            self.conn.commit()
        if "active_minutes" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN active_minutes INTEGER")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN active_days INTEGER")
            self.conn.commit()
        if "project_id" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN project_id TEXT")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN cwd TEXT")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN git_branch TEXT")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN cc_version TEXT")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN entrypoint TEXT")
            self.conn.commit()
        if "message_count" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN message_count INTEGER DEFAULT 0")
            self.conn.commit()
        if "is_automated" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN is_automated INTEGER DEFAULT 0")
            self.conn.commit()
        if "machine" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN machine TEXT")
            self.conn.commit()
        # N8 friction counts: NULL (not 0) until the row is re-parsed, so
        # `sessions friction` can leave unmeasured sessions out.
        if "interrupts" not in existing_cols:
            self.conn.execute("ALTER TABLE sessions ADD COLUMN interrupts INTEGER")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN tool_errors INTEGER")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN ask_user_questions INTEGER")
            self.conn.execute("ALTER TABLE sessions ADD COLUMN corrections INTEGER")
            self.conn.commit()

    def _ensure_session_content_table(self) -> None:
        """Create the search FTS5 table, or rebuild it if it's still the pre-N1
        shape (no `role` column, so only user prompts were ever searchable --
        fixes G1). FTS5 virtual tables can't ALTER TABLE ADD COLUMN, and this
        table is a pure snapshot rebuilt by every parse anyway, so the fix is to
        drop and recreate it; content reappears as sessions get re-parsed
        (the parser_version bump ensures that happens)."""
        row = self.conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='session_content'"
        ).fetchone()
        if row and "role" not in row[0]:
            self.conn.execute("DROP TABLE session_content")
            row = None
        if not row:
            self.conn.execute("""
                CREATE VIRTUAL TABLE session_content USING fts5(
                    session_id UNINDEXED,
                    role UNINDEXED,
                    content,
                    tokenize='porter unicode61'
                )
            """)

    def _file_hash(self, path: Path) -> str:
        """Quick hash based on size + mtime (not content — too slow for backfill)."""
        stat = path.stat()
        return hashlib.md5(f"{stat.st_size}:{stat.st_mtime}".encode()).hexdigest()

    @staticmethod
    def _is_automated_session(
        context: dict, real_user_turns: int, file_rows: list[dict], exclude_projects: list[str]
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

    def _parse_session(self, session_path: Path, source_env: str = None) -> dict | None:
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
            facts.cwd, project_dir, _stored_project_id(self.conn, session_id)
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

    def index_session(self, session_id: str = None, file_path: str = None) -> bool:
        """Index a single session. Provide either session_id or file_path."""
        if file_path:
            path = Path(file_path)
        elif session_id:
            # Find the file across all project dirs
            path = self._find_session_file(session_id)
        else:
            return False

        if not path or not path.exists():
            print(f"Session file not found: {session_id or file_path}", file=sys.stderr)
            return False

        source_env = None
        for pd in self.projects_dirs:
            if str(path).startswith(str(pd)):
                source_env = str(pd)
                break

        data = self._parse_session(path, source_env=source_env)
        if not data:
            return False

        return self._upsert_session(data)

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
        existing = self.conn.execute(
            "SELECT source_env, file_path FROM sessions WHERE session_id=?", (session_id,)
        ).fetchone()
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
        existing = self.conn.execute("SELECT project_id FROM projects WHERE project_id=?", (project_id,)).fetchone()
        if existing:
            self.conn.execute(
                "UPDATE projects SET name=?, last_seen=? WHERE project_id=?",
                (name, now, project_id),
            )
        else:
            self.conn.execute(
                "INSERT INTO projects (project_id, name, first_seen, last_seen) VALUES (?, ?, ?, ?)",
                (project_id, name, now, now),
            )

    def _upsert_session(self, data: dict) -> bool:
        """Insert or update a session in the DB."""
        try:
            self._warn_if_env_collision(data["session_id"], data.get("source_env"))
            now = datetime.now().isoformat()

            self.conn.execute(
                """
                INSERT INTO sessions (
                    session_id, project, project_name, title, title_display, tags,
                    client, machine, file_path, source_env, file_size, exchange_count,
                    message_count,
                    start_time, end_time, duration_minutes, model, has_compaction,
                    compaction_count, active_minutes, active_days,
                    project_id, cwd, git_branch, cc_version, entrypoint, is_automated,
                    interrupts, tool_errors, ask_user_questions, corrections,
                    parser_version, indexed_at, last_modified, file_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                          ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    project=excluded.project, project_name=excluded.project_name,
                    file_path=excluded.file_path, start_time=excluded.start_time,
                    title=excluded.title, title_display=excluded.title_display,
                    tags=excluded.tags, client=excluded.client,
                    machine=excluded.machine,
                    source_env=excluded.source_env,
                    file_size=excluded.file_size, exchange_count=excluded.exchange_count,
                    message_count=excluded.message_count,
                    end_time=excluded.end_time, duration_minutes=excluded.duration_minutes,
                    model=excluded.model, has_compaction=excluded.has_compaction,
                    compaction_count=excluded.compaction_count,
                    active_minutes=excluded.active_minutes, active_days=excluded.active_days,
                    project_id=excluded.project_id, cwd=excluded.cwd,
                    git_branch=excluded.git_branch, cc_version=excluded.cc_version,
                    entrypoint=excluded.entrypoint,
                    is_automated=excluded.is_automated,
                    interrupts=excluded.interrupts, tool_errors=excluded.tool_errors,
                    ask_user_questions=excluded.ask_user_questions, corrections=excluded.corrections,
                    parser_version=excluded.parser_version,
                    indexed_at=excluded.indexed_at, last_modified=excluded.last_modified,
                    file_hash=excluded.file_hash
            """,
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
            self.conn.execute("DELETE FROM session_tools WHERE session_id=?", (data["session_id"],))
            for tool, count in data["tools"].items():
                self.conn.execute(
                    "INSERT INTO session_tools (session_id, tool_name, use_count) VALUES (?, ?, ?)",
                    (data["session_id"], tool, count),
                )

            # Upsert agents
            self.conn.execute("DELETE FROM session_agents WHERE session_id=?", (data["session_id"],))
            for agent, count in data["agents"].items():
                self.conn.execute(
                    "INSERT INTO session_agents (session_id, agent_name, invocation_count) VALUES (?, ?, ?)",
                    (data["session_id"], agent, count),
                )

            # Upsert skills (snapshot, like tools/agents -- F2)
            self.conn.execute("DELETE FROM session_skills WHERE session_id=?", (data["session_id"],))
            for (skill_name, source), count in data["skills"].items():
                self.conn.execute(
                    "INSERT INTO session_skills (session_id, skill_name, source, use_count) VALUES (?, ?, ?, ?)",
                    (data["session_id"], skill_name, source, count),
                )

            # Upsert models (snapshot, like tools/agents/skills -- F6)
            self.conn.execute("DELETE FROM session_models WHERE session_id=?", (data["session_id"],))
            for m in data["models"]:
                self.conn.execute(
                    """INSERT INTO session_models (
                        session_id, model, messages, input_tokens, output_tokens,
                        cache_creation_input_tokens, cache_read_input_tokens
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        data["session_id"],
                        m["model"],
                        m["messages"],
                        m["input_tokens"],
                        m["output_tokens"],
                        m["cache_creation_input_tokens"],
                        m["cache_read_input_tokens"],
                    ),
                )

            self._upsert_session_content(data)
            self._upsert_session_files(data)
            self._upsert_session_activity(data)
            self._upsert_session_events(data)

            # Add topics from compaction summaries (don't delete existing hook-captured topics)
            for topic in data["topics"]:
                # Check if this exact topic already exists
                existing = self.conn.execute(
                    "SELECT id FROM session_topics WHERE session_id=? AND topic=? AND source=?",
                    (data["session_id"], topic["topic"], topic["source"]),
                ).fetchone()
                if not existing:
                    self.conn.execute(
                        "INSERT INTO session_topics (session_id, topic, captured_at, exchange_number, source) VALUES (?, ?, ?, ?, ?)",
                        (
                            data["session_id"],
                            topic["topic"],
                            topic["captured_at"],
                            topic["exchange_number"],
                            topic["source"],
                        ),
                    )

            self.conn.commit()
            return True

        except Exception as e:
            print(f"Error upserting {data['session_id']}: {e}", file=sys.stderr)
            self.conn.rollback()
            return False

    def _upsert_session_content(self, data: dict) -> None:
        """Upsert the FTS search rows -- one per role present (N1, fixes G1).
        Snapshot lifecycle, same as tools/agents/skills/models."""
        self.conn.execute("DELETE FROM session_content WHERE session_id=?", (data["session_id"],))
        for role, content in (
            ("user", data["fts_content"]),
            ("assistant", data["fts_assistant_content"]),
            ("summary", data["fts_summary_content"]),
        ):
            if content:
                self.conn.execute(
                    "INSERT INTO session_content (session_id, role, content) VALUES (?, ?, ?)",
                    (data["session_id"], role, content),
                )

    def _upsert_session_files(self, data: dict) -> None:
        """Upsert the files-touched rows (N2, fixes G2). Snapshot lifecycle,
        same as tools/agents/skills/models/content."""
        self.conn.execute("DELETE FROM session_files WHERE session_id=?", (data["session_id"],))
        for f in data["files"]:
            self.conn.execute(
                """INSERT INTO session_files (
                    session_id, path, rel_path, op, count, first_ts, last_ts
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (data["session_id"], f["path"], f["rel_path"], f["op"], f["count"], f["first_ts"], f["last_ts"]),
            )

    def _upsert_session_activity(self, data: dict) -> None:
        """Upsert the per-local-day active-minutes rows (N5, serves UC3).
        Snapshot lifecycle, same as the other derived per-session tables."""
        self.conn.execute("DELETE FROM session_activity WHERE session_id=?", (data["session_id"],))
        for local_date, minutes in data["activity_by_day"].items():
            self.conn.execute(
                "INSERT INTO session_activity (session_id, local_date, active_minutes) VALUES (?, ?, ?)",
                (data["session_id"], local_date, minutes),
            )

    def _upsert_session_events(self, data: dict) -> None:
        """Upsert the ordered event log (N7). Snapshot lifecycle, same as
        the other derived per-session tables -- every row is rederivable
        from the transcript, unlike hook_* topics."""
        self.conn.execute("DELETE FROM session_events WHERE session_id=?", (data["session_id"],))
        self.conn.executemany(
            "INSERT INTO session_events (session_id, seq, ts, kind, name, detail) VALUES (?, ?, ?, ?, ?, ?)",
            [(data["session_id"], e["seq"], e["ts"], e["kind"], e["name"], e["detail"]) for e in data["events"]],
        )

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

    def backfill_all(self, progress_interval: int = 100, force: bool = False) -> dict:
        """Index all existing sessions. Returns stats dict.

        force=True re-parses every file regardless of file_hash or parser_version.
        """
        stats = {"total": 0, "indexed": 0, "skipped": 0, "errors": 0}
        # Collect (session_path, source_env) pairs across all configured dirs
        session_files: list[tuple[Path, str]] = []

        for projects_dir in self.projects_dirs:
            if not projects_dir.exists():
                continue
            source_env = str(projects_dir)
            for project_dir in projects_dir.iterdir():
                if not project_dir.is_dir():
                    continue
                for f in project_dir.glob("*.jsonl"):
                    session_files.append((f, source_env))

        stats["total"] = len(session_files)
        print(f"Found {stats['total']} session files to index")

        for i, (session_path, source_env) in enumerate(session_files):
            if (i + 1) % progress_interval == 0:
                print(f"  Progress: {i + 1}/{stats['total']} ({stats['indexed']} indexed, {stats['errors']} errors)")

            session_id = session_path.stem
            current_hash = self._file_hash(session_path)
            existing = self.conn.execute(
                "SELECT file_hash, file_path, source_env, parser_version FROM sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
            if not self._needs_reparse(existing, current_hash, force, session_path):
                # Backfill source_env for sessions that were indexed before this column existed
                if existing["source_env"] is None:
                    self.conn.execute("UPDATE sessions SET source_env=? WHERE session_id=?", (source_env, session_id))
                    self.conn.commit()
                stats["skipped"] += 1
                continue

            data = self._parse_session(session_path, source_env=source_env)
            if not data:
                stats["errors"] += 1
                continue

            if self._upsert_session(data):
                stats["indexed"] += 1
            else:
                stats["errors"] += 1

        _prune_projects(self.conn)
        print(
            f"\nBackfill complete: {stats['indexed']} indexed, {stats['skipped']} unchanged, {stats['errors']} errors"
        )
        return stats

    def index_incremental(self, force: bool = False) -> dict:
        """Index new or modified sessions since last run."""
        stats = {"checked": 0, "indexed": 0, "unchanged": 0, "errors": 0}

        for projects_dir in self.projects_dirs:
            if not projects_dir.exists():
                continue
            source_env = str(projects_dir)
            for project_dir in projects_dir.iterdir():
                if not project_dir.is_dir():
                    continue
                for session_path in project_dir.glob("*.jsonl"):
                    stats["checked"] += 1
                    session_id = session_path.stem
                    current_hash = self._file_hash(session_path)

                    existing = self.conn.execute(
                        "SELECT file_hash, file_path, parser_version FROM sessions WHERE session_id=?",
                        (session_id,),
                    ).fetchone()

                    if not self._needs_reparse(existing, current_hash, force, session_path):
                        stats["unchanged"] += 1
                        continue

                    data = self._parse_session(session_path, source_env=source_env)
                    if not data:
                        stats["errors"] += 1
                        continue

                    if self._upsert_session(data):
                        stats["indexed"] += 1
                    else:
                        stats["errors"] += 1

        _prune_projects(self.conn)
        return stats

    def get_stats(self) -> dict:
        """Get database statistics."""
        stats = {}
        stats["total_sessions"] = self.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        stats["total_topics"] = self.conn.execute("SELECT COUNT(*) FROM session_topics").fetchone()[0]
        stats["total_tools"] = self.conn.execute("SELECT COUNT(DISTINCT tool_name) FROM session_tools").fetchone()[0]
        stats["total_agents"] = self.conn.execute("SELECT COUNT(DISTINCT agent_name) FROM session_agents").fetchone()[0]

        # Sessions by project
        rows = self.conn.execute(
            "SELECT project_name, COUNT(*) as cnt FROM sessions GROUP BY project_name ORDER BY cnt DESC"
        ).fetchall()
        stats["by_project"] = {r["project_name"]: r["cnt"] for r in rows}

        # Sessions by client
        rows = self.conn.execute(
            "SELECT client, COUNT(*) as cnt FROM sessions WHERE client IS NOT NULL GROUP BY client ORDER BY cnt DESC"
        ).fetchall()
        stats["by_client"] = {r["client"]: r["cnt"] for r in rows}

        # Top tools
        rows = self.conn.execute(
            "SELECT tool_name, SUM(use_count) as total FROM session_tools GROUP BY tool_name ORDER BY total DESC LIMIT 10"
        ).fetchall()
        stats["top_tools"] = {r["tool_name"]: r["total"] for r in rows}

        # Sessions with topics
        stats["sessions_with_topics"] = self.conn.execute(
            "SELECT COUNT(DISTINCT session_id) FROM session_topics"
        ).fetchone()[0]

        # Date range
        row = self.conn.execute(
            "SELECT MIN(start_time) as earliest, MAX(start_time) as latest FROM sessions WHERE start_time IS NOT NULL"
        ).fetchone()
        stats["date_range"] = {
            "earliest": row["earliest"][:10] if row["earliest"] else None,
            "latest": row["latest"][:10] if row["latest"] else None,
        }

        return stats

    def add_topic(self, session_id: str, topic: str, source: str, exchange_number: int = None):
        """Add a topic entry for a session."""
        self.conn.execute(
            "INSERT INTO session_topics (session_id, topic, captured_at, exchange_number, source) VALUES (?, ?, ?, ?, ?)",
            (session_id, topic, datetime.now().isoformat(), exchange_number, source),
        )
        self.conn.commit()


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
            stats = indexer.get_stats()
            print(json.dumps(stats, indent=2))
        else:
            parser.print_help()
    finally:
        indexer.close()


if __name__ == "__main__":
    main()
