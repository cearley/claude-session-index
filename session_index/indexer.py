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

import hashlib
import json
import socket
import sqlite3
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

try:
    from . import config
    from . import text as text_rules
except ImportError:
    import config
    import text as text_rules

# Bump whenever _parse_session's output changes in a way existing rows should pick up.
# backfill_all/index_incremental re-parse a row when its stored parser_version is older
# than this, even if the source file's hash hasn't changed (DOMAIN.md invariant 2).
PARSER_VERSION = 11


def resolve_project_identity(cwd_path: str | None) -> tuple[str | None, str | None]:
    """Derive a stable project identity from a session's working directory (F5,
    fixes B6/G6). Walks up from cwd looking for a git root (only possible when cwd
    still exists on the indexing machine); falls back to the last path segment
    otherwise. Returns (project_id, display_name) -- project_id is a lowercase
    merge key so e.g. 'Time-Tracking' and 'time-tracking' collapse to one project;
    display_name keeps spaces instead of hyphens/underscores for readability.
    """
    if not cwd_path:
        return None, None
    path = Path(cwd_path)
    root = path
    if path.exists():
        current = path
        while True:
            if (current / ".git").exists():
                root = current
                break
            if current.parent == current:
                break
            current = current.parent
    display = root.name.replace("-", " ").replace("_", " ").strip() or root.name
    return display.lower(), display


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
        self.project_name_map = config.get_project_names()
        self.clients = config.get_clients()
        self.default_client = config.get_default_client()
        self.exclude_projects = config.get_exclude_projects()
        self.conn = None

    def connect(self):
        """Open DB connection and ensure schema exists."""
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._create_schema()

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

            CREATE INDEX IF NOT EXISTS idx_activity_date ON session_activity(local_date);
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
    def _split_gap_across_days(start: datetime, end: datetime) -> dict:
        """One active gap's seconds, bucketed by the local calendar day(s) it
        spans (N5, serves UC3): a gap that crosses local midnight is split
        proportionally rather than attributed whole to its start or end day."""
        seconds_by_day = {}
        cursor = start
        while cursor < end:
            day_end = datetime.combine(cursor.date() + timedelta(days=1), time.min, tzinfo=cursor.tzinfo)
            segment_end = min(end, day_end)
            seconds_by_day[cursor.date()] = (
                seconds_by_day.get(cursor.date(), 0.0) + (segment_end - cursor).total_seconds()
            )
            cursor = segment_end
        return seconds_by_day

    def _compute_activity_by_day(self, timestamps: list[str]) -> dict:
        """Active minutes per local calendar date (N5, serves UC3 -- feeds
        `sessions activity`). Same idle-gap exclusion as _compute_activity,
        but bucketed by day instead of summed into one total."""
        idle_gap_seconds = config.get_idle_gap_minutes() * 60
        parsed = []
        for ts in timestamps:
            try:
                parsed.append(datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone())
            except ValueError:
                continue
        parsed.sort()
        seconds_by_day: dict = {}
        for prev, curr in zip(parsed, parsed[1:]):
            gap = (curr - prev).total_seconds()
            if gap > idle_gap_seconds:
                continue
            for day, secs in self._split_gap_across_days(prev, curr).items():
                seconds_by_day[day] = seconds_by_day.get(day, 0.0) + secs
        return {day.isoformat(): int(secs / 60) for day, secs in seconds_by_day.items()}

    def _compute_activity(self, timestamps: list[str]) -> tuple[int, int]:
        """Active minutes (gaps over idle_gap_minutes don't count) and distinct
        local-calendar-day count (F4, fixes B5 -- duration_minutes conflated idle
        time with active time). active_minutes is the sum of the per-day
        breakdown (N5) so the two always agree exactly, never drifting apart
        from independent rounding."""
        by_day_minutes = self._compute_activity_by_day(timestamps)
        active_minutes = sum(by_day_minutes.values())
        local_dates = set()
        for ts in timestamps:
            try:
                local_dates.add(datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date())
            except ValueError:
                continue
        return active_minutes, len(local_dates)

    def _extract_tool_usage(self, entry: dict, tools: dict, agents: dict, skills: dict) -> None:
        """Count tool_use blocks in one assistant entry; routes Agent/Task to `agents`
        and Skill to `skills` (F2, fixes B3/G3)."""
        msg_content = entry.get("message", {}).get("content", [])
        if not isinstance(msg_content, list):
            return
        for item in msg_content:
            if not (isinstance(item, dict) and item.get("type") == "tool_use"):
                continue
            tool = item.get("name", "")
            tools[tool] = tools.get(tool, 0) + 1
            tool_input = item.get("input", {}) or {}

            if tool in ("Agent", "Task"):
                agent_type = tool_input.get("subagent_type") or "general-purpose"
                agents[agent_type] = agents.get(agent_type, 0) + 1
            elif tool == "Skill":
                skill_name = tool_input.get("skill")
                if skill_name:
                    key = (skill_name, "tool")
                    skills[key] = skills.get(key, 0) + 1

    @staticmethod
    def _extract_file_usage(entry: dict, files: dict, timestamp: str | None) -> None:
        """Tally Read/Edit/Write/MultiEdit/NotebookEdit tool_use paths touched in
        one assistant entry (N2, fixes G2). Grep/Glob path arguments are
        deliberately excluded -- a search root isn't a file "touched"."""
        msg_content = entry.get("message", {}).get("content", [])
        if not isinstance(msg_content, list):
            return
        path_keys = {
            "Read": "file_path",
            "Edit": "file_path",
            "Write": "file_path",
            "MultiEdit": "file_path",
            "NotebookEdit": "notebook_path",
        }
        for item in msg_content:
            if not (isinstance(item, dict) and item.get("type") == "tool_use"):
                continue
            tool = item.get("name", "")
            path_key = path_keys.get(tool)
            if not path_key:
                continue
            path = (item.get("input", {}) or {}).get(path_key)
            if not path:
                continue
            row = files.setdefault((path, tool), {"count": 0, "first_ts": timestamp, "last_ts": timestamp})
            row["count"] += 1
            row["last_ts"] = timestamp

    @staticmethod
    def _build_file_rows(files: dict, cwd: str | None) -> list[dict]:
        """Resolve each tallied (path, op) into a session_files row, computing
        rel_path relative to the session's resolved cwd when possible (N2, fixes
        G2)."""
        rows = []
        for (path, op), usage in files.items():
            rel_path = None
            if cwd:
                try:
                    rel_path = str(Path(path).relative_to(cwd))
                except ValueError:
                    rel_path = None
            rows.append({"path": path, "rel_path": rel_path, "op": op, **usage})
        return rows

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
        tmp_prefixes = ("/private/tmp", "/tmp")  # noqa: S108
        if cwd and cwd.startswith(tmp_prefixes):
            return True
        if context.get("entrypoint") == "sdk-cli":
            return True
        if real_user_turns <= 1 and not file_rows:
            return True
        haystack = f"{context.get('project_dir', '')} {context.get('project_name') or ''}".lower()
        return any(excluded.lower() in haystack for excluded in exclude_projects)

    @staticmethod
    def _extract_model_usage(entry: dict, model_usage: dict, seen_message_ids: set) -> None:
        """Tally one assistant entry's model + token usage, deduping streamed
        duplicate chunks by `message.id` (F6, shared with N4 -- verified Dec 2026
        that a duplicate chunk repeats the *final* usage, not a partial one, so
        skipping already-seen ids is correct, not just an approximation)."""
        msg = entry.get("message", {})
        model = msg.get("model")
        if not model:
            return
        msg_id = msg.get("id")
        if msg_id:
            if msg_id in seen_message_ids:
                return
            seen_message_ids.add(msg_id)
        row = model_usage.setdefault(
            model,
            {
                "messages": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
            },
        )
        row["messages"] += 1
        usage = msg.get("usage") or {}
        for field in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            row[field] += usage.get(field) or 0

    @staticmethod
    def _track_session_context(
        entry: dict, cwd_counts: dict, version_counts: dict, entrypoint_counts: dict
    ) -> str | None:
        """Tally one entry's cwd/version/entrypoint (most-common wins) and return
        its gitBranch, if any, so the caller can keep the last-seen value (F5,
        fixes B6/G6 -- cwd/version rarely change mid-session, but branch does,
        e.g. on `git checkout`)."""
        cwd = entry.get("cwd")
        if cwd:
            cwd_counts[cwd] = cwd_counts.get(cwd, 0) + 1
        version = entry.get("version")
        if version:
            version_counts[version] = version_counts.get(version, 0) + 1
        entrypoint = entry.get("entrypoint")
        if entrypoint:
            entrypoint_counts[entrypoint] = entrypoint_counts.get(entrypoint, 0) + 1
        return entry.get("gitBranch")

    def _resolve_session_context(
        self, cwd_counts: dict, version_counts: dict, entrypoint_counts: dict, project_dir: str
    ) -> tuple[str | None, str | None, str | None, str | None, str | None]:
        """Reduce the per-entry tallies from `_track_session_context` to one
        cwd/version/entrypoint (most-common) plus the resolved project identity
        (F5, fixes B6/G6). A config.project_names override -- keyed by the raw
        dir name (back-compat) or by the new project_id -- wins over the
        cwd-derived display name."""
        cwd = max(cwd_counts, key=cwd_counts.get) if cwd_counts else None
        cc_version = max(version_counts, key=version_counts.get) if version_counts else None
        entrypoint = max(entrypoint_counts, key=entrypoint_counts.get) if entrypoint_counts else None
        project_id, project_display = resolve_project_identity(cwd)
        if project_id:
            project_display = (
                self.project_name_map.get(project_dir) or self.project_name_map.get(project_id) or project_display
            )
        return cwd, cc_version, entrypoint, project_id, project_display

    @staticmethod
    def _resolve_model(model_usage: dict) -> tuple[str | None, list[dict]]:
        """Pick the session-level `model` as the most-used *non-synthetic* model
        by message count (F6, fixes B7 -- the old code kept whichever model the
        first assistant entry happened to use, which could be a synthetic/error
        placeholder like `<synthetic>`). Falls back to the most-used model overall
        if every model seen was synthetic. Also returns the full per-model
        breakdown for the `session_models` table (shared with N4)."""
        models = [{"model": m, **usage} for m, usage in model_usage.items()]
        if not models:
            return None, models
        real = [m for m in models if not m["model"].startswith("<")]
        candidates = real or models
        best = max(candidates, key=lambda m: m["messages"])
        return best["model"], models

    def _parse_session(self, session_path: Path, source_env: str = None) -> dict | None:
        """Parse a session JSONL file into indexable data."""
        session_id = session_path.stem
        project_dir = session_path.parent.name

        user_prompts = []
        assistant_texts = []
        files = {}
        tools = {}
        agents = {}
        skills = {}
        model_usage = {}
        seen_message_ids = set()
        real_user_turns = 0
        message_count = 0
        start_time = None
        end_time = None
        all_timestamps = []
        has_compaction = False
        compaction_count = 0
        title = None
        title_display = None
        tags_str = None
        summaries = []
        cwd_counts = {}
        version_counts = {}
        entrypoint_counts = {}
        git_branch = None

        try:
            with open(session_path, encoding="utf-8", errors="ignore") as f:
                for line in f:
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    entry_type = entry.get("type")
                    branch = self._track_session_context(entry, cwd_counts, version_counts, entrypoint_counts)
                    if branch:
                        git_branch = branch
                    timestamp = entry.get("timestamp")

                    # Track timestamps
                    if timestamp:
                        if start_time is None:
                            start_time = timestamp
                        end_time = timestamp
                        all_timestamps.append(timestamp)

                    # Custom title (latest wins)
                    if entry_type == "custom-title":
                        title_display = entry.get("customTitle", "")
                        # Parse ">>> NAME ... [tags]" format
                        if title_display.startswith(">>>"):
                            parts = title_display.split("......")
                            name_part = parts[0].replace(">>>", "").strip()
                            title = name_part
                            if len(parts) > 1:
                                tag_part = parts[-1].strip().strip("[]<>").strip()
                                if tag_part:
                                    tags_str = tag_part

                    # Legacy compaction marker (pre-compact_boundary format)
                    if entry_type == "summary":
                        has_compaction = True
                        compaction_count += 1
                        summary_text = entry.get("summary", "")
                        if summary_text:
                            # Parse JSON summaries to extract clean title/text
                            if summary_text.strip().startswith("{"):
                                try:
                                    parsed = json.loads(summary_text)
                                    clean = parsed.get("title", "") or parsed.get("summary", "") or summary_text
                                    summaries.append(clean)
                                except (json.JSONDecodeError, AttributeError):
                                    summaries.append(summary_text)
                            else:
                                summaries.append(summary_text)

                    # Current compaction marker: type:"system", subtype:"compact_boundary"
                    # (F3, fixes B4 -- verified against real session files Dec 2026).
                    if entry_type == "system" and entry.get("subtype") == "compact_boundary":
                        has_compaction = True
                        compaction_count += 1

                    # Count raw entries (B10: the old, overcounting exchange_count)
                    if entry_type in ("user", "assistant"):
                        message_count += 1

                    if entry_type == "user":
                        classified = text_rules.classify_user_entry(entry)
                        if classified.kind == text_rules.EntryKind.COMPACTION_SUMMARY:
                            summaries.append(classified.text)
                        elif classified.kind == text_rules.EntryKind.SLASH_COMMAND:
                            real_user_turns += 1
                            key = (classified.slash_name, "slash")
                            skills[key] = skills.get(key, 0) + 1
                            if len(classified.text) > 10:
                                user_prompts.append(classified.text)
                        elif classified.kind == text_rules.EntryKind.REAL:
                            real_user_turns += 1
                            if len(classified.text) > 10:
                                user_prompts.append(classified.text)

                    # Extract tool usage, model/token usage, and reply text
                    if entry_type == "assistant":
                        msg = entry.get("message", {})
                        msg_id = msg.get("id")
                        is_streamed_duplicate = bool(msg_id) and msg_id in seen_message_ids
                        self._extract_tool_usage(entry, tools, agents, skills)
                        self._extract_model_usage(entry, model_usage, seen_message_ids)
                        self._extract_file_usage(entry, files, timestamp)
                        if not is_streamed_duplicate:
                            reply_text = text_rules.extract_text_from_content(msg.get("content", "")).strip()
                            if reply_text:
                                assistant_texts.append(reply_text)

        except Exception as e:
            print(f"Error parsing {session_id}: {e}", file=sys.stderr)
            return None

        # Auto-generate title if none was set explicitly
        if not title_display and summaries:
            title_display = summaries[0][:80]
            if len(summaries[0]) > 80:
                title_display = summaries[0][:77] + "..."
            title = title_display
        elif not title_display and user_prompts:
            # Use first substantial user message, skipping bad title candidates
            title_display = self._pick_title_from_prompts(user_prompts)
            if title_display:
                title = title_display

        # Auto-derive tags from skills/slash-commands used when the old
        # ">>> NAME ...... [tags]" title convention didn't set any explicitly
        # (F7, fixes B7). Explicit title-tags always win.
        if not tags_str and skills:
            tags_str = ", ".join(sorted({name.lstrip("/") for name, _source in skills}))

        # Detect client from user prompts + file paths in tool calls
        client = None
        if self.clients:
            all_text = " ".join(user_prompts[:10]).lower()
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

        # Calculate duration
        duration = None
        if start_time and end_time:
            try:
                s = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
                e = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
                duration = int((e - s).total_seconds() / 60)
            except:
                pass

        active_minutes, active_days = self._compute_activity(all_timestamps)
        activity_by_day = self._compute_activity_by_day(all_timestamps)

        cwd, cc_version, entrypoint, project_id, project_display = self._resolve_session_context(
            cwd_counts, version_counts, entrypoint_counts, project_dir
        )
        model, models = self._resolve_model(model_usage)
        file_rows = self._build_file_rows(files, cwd)
        project_name = self.project_name_map.get(project_dir, project_dir)
        is_automated = self._is_automated_session(
            {"cwd": cwd, "entrypoint": entrypoint, "project_dir": project_dir, "project_name": project_name},
            real_user_turns,
            file_rows,
            getattr(self, "exclude_projects", []),
        )

        # Build FTS content from user prompts (truncated to avoid huge entries)
        fts_content = "\n".join(user_prompts[:50])
        if len(fts_content) > 100000:
            fts_content = fts_content[:100000]

        # Claude's reply text, excluding tool_use blocks (N1, fixes G1/serves UC1).
        # Unlike user prompts above, truncation keeps the *end* -- the most recent
        # exchanges matter more than the start of a long session.
        assistant_cap = config.get_assistant_text_cap()
        fts_assistant_content = "\n".join(assistant_texts)
        if len(fts_assistant_content) > assistant_cap:
            fts_assistant_content = fts_assistant_content[-assistant_cap:]

        # Compaction summaries, full text (not the 120-char topic preview below).
        fts_summary_content = "\n".join(summaries)

        # Add summaries as bonus topic data
        topic_entries = []
        for summary in summaries:
            topic_entries.append(
                {
                    "topic": summary[:120],
                    "source": "compaction_summary",
                    "captured_at": end_time or datetime.now().isoformat(),
                    "exchange_number": None,
                }
            )

        return {
            "session_id": session_id,
            "project": project_dir,
            "project_name": project_name,
            "title": title,
            "title_display": title_display,
            "tags": tags_str,
            "client": client,
            "machine": socket.gethostname(),
            "file_path": str(session_path),
            "source_env": source_env,
            "file_size": session_path.stat().st_size,
            "exchange_count": real_user_turns,
            "message_count": message_count,
            "start_time": start_time,
            "end_time": end_time,
            "duration_minutes": duration,
            "active_minutes": active_minutes,
            "active_days": active_days,
            "activity_by_day": activity_by_day,
            "project_id": project_id,
            "project_display": project_display,
            "cwd": cwd,
            "git_branch": git_branch,
            "cc_version": cc_version,
            "entrypoint": entrypoint,
            "is_automated": 1 if is_automated else 0,
            "model": model,
            "has_compaction": 1 if has_compaction else 0,
            "compaction_count": compaction_count,
            "parser_version": PARSER_VERSION,
            "file_hash": self._file_hash(session_path),
            "tools": tools,
            "agents": agents,
            "skills": skills,
            "models": models,
            "fts_content": fts_content,
            "fts_assistant_content": fts_assistant_content,
            "fts_summary_content": fts_summary_content,
            "files": file_rows,
            "topics": topic_entries,
        }

    # First-line patterns that make bad auto-titles
    _SKIP_TITLE_PREFIXES = (
        "#",  # Markdown headers (## Curation Data, etc.)
        "You are",  # Agent system prompts
        "Caveat:",  # System caveats injected by hooks
        "Explore the",  # Agent exploration prompts
    )

    def _pick_title_from_prompts(self, user_prompts: list) -> str | None:
        """Pick the best user message to use as auto-title, skipping system noise."""
        for prompt in user_prompts[:5]:
            first_line = prompt.strip().split("\n")[0].strip()
            if len(first_line) <= 10:
                continue
            if any(first_line.startswith(p) for p in self._SKIP_TITLE_PREFIXES):
                continue
            if len(first_line) > 80:
                return first_line[:77] + "..."
            return first_line
        return None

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
        """Find session file by ID across all configured projects directories."""
        for projects_dir in self.projects_dirs:
            if not projects_dir.exists():
                continue
            for project_dir in projects_dir.iterdir():
                if not project_dir.is_dir():
                    continue
                candidate = project_dir / f"{session_id}.jsonl"
                if candidate.exists():
                    return candidate
        return None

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
        maps to the same project_id, so it's only ever created once and then has
        its name/last_seen kept current; it is never deleted by a re-index."""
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
                    parser_version, indexed_at, last_modified, file_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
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

    def _needs_reparse(self, existing, current_hash: str, force: bool) -> bool:
        """True if a session row must be (re)parsed: forced, missing, hash-changed,
        or stamped by an older PARSER_VERSION (DOMAIN.md invariant 2)."""
        if force or not existing:
            return True
        if existing["file_hash"] != current_hash:
            return True
        stored_version = existing["parser_version"]
        return stored_version is None or stored_version < PARSER_VERSION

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
                "SELECT file_hash, source_env, parser_version FROM sessions WHERE session_id=?", (session_id,)
            ).fetchone()
            if not self._needs_reparse(existing, current_hash, force):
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
                        "SELECT file_hash, parser_version FROM sessions WHERE session_id=?", (session_id,)
                    ).fetchone()

                    if not self._needs_reparse(existing, current_hash, force):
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
            if indexer.index_session(session_id=args.index):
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
