"""The `sessions resume` card (N3, serves UC5, "where did we leave off"): the
session's last prompts and reply, the files it touched, its last compaction
summary, and the exact command to resume it. Also `env_label`, the env:<name>
label the CLI and analytics print for a session's environment."""

import json
import shlex
from pathlib import Path
from typing import cast

try:
    from . import records, transcripts
    from . import text as text_rules
    from .records import FindSession, FoundSession, SessionFile
    from .search import SessionSearch
    from .search_filters import env_name
except ImportError:
    import records
    import text as text_rules
    import transcripts
    from records import FindSession, FoundSession, SessionFile
    from search import SessionSearch
    from search_filters import env_name


def env_label(source_env: str) -> str:
    """Derive env:<name> label from a source_env path.

    /Users/alice/.claude-personal/projects → env:personal
    /Users/alice/.claude-work/projects     → env:work
    /Users/alice/.claude/projects          → env:claude
    Custom paths (e.g. /custom/sessions)  → env:sessions (last segment, no stripping)
    """
    return f"env:{env_name(source_env)}"


def last_messages(session_path: str | Path, n_user: int = 3) -> records.LastMessages:
    """The most recent cleaned user prompts and Claude's last substantial reply
    from a session's raw JSONL (N3, serves UC5's "where did we leave off").

    Reads the transcript directly rather than session_content (N1), which
    holds one concatenated blob per role and so can't recover individual
    messages or their order. Uses text.py's F1 cleaning rules, so "cleaned
    user prompt" means the same thing here as it does to the indexer.
    """
    path = Path(session_path)
    if not path.exists():
        return records.LastMessages(user_prompts=(), last_assistant=None)

    user_prompts: list[str] = []
    last_assistant = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue

            entry_type = entry.get("type")
            if entry_type == "user":
                cleaned = text_rules.clean_user_text(entry)
                if cleaned:
                    user_prompts.append(cleaned)
            elif entry_type == "assistant":
                msg = entry.get("message", {}) or {}
                reply = text_rules.extract_text_from_content(cast("object", msg.get("content", ""))).strip()
                if reply:
                    last_assistant = reply

    return records.LastMessages(user_prompts=tuple(user_prompts[-n_user:]), last_assistant=last_assistant)


def resume_command(r: FindSession) -> str:
    """The exact command to resume a session (N3, serves UC5): `cd <cwd> &&
    [CLAUDE_CONFIG_DIR=<env dir>] claude --resume <id>`. CLAUDE_CONFIG_DIR is
    left out for the default ~/.claude environment -- recognized by name, not
    by comparing against this machine's actual home directory, since the
    session being resumed may not be this machine's. Paths are shell-quoted,
    and the `cd` part is dropped when no cwd was recorded."""
    cwd = r.cwd
    cd = f"cd {shlex.quote(cwd)} && " if cwd else ""
    prefix = ""
    source_env = r.source_env
    if source_env:
        env_dir = source_env.rstrip("/")
        if env_dir.endswith("/projects"):
            env_dir = env_dir[: -len("/projects")]
        if not env_dir.endswith("/.claude"):
            prefix = f"CLAUDE_CONFIG_DIR={shlex.quote(env_dir)} "
    return f"{cd}{prefix}claude --resume {r.session_id}"


def format_resume_meta(r: FindSession) -> str:
    meta: list[str] = []
    if r.start_time:
        meta.append(r.start_time[:16])
    if r.source_env:
        meta.append(env_label(r.source_env))
    if r.active_minutes is not None:
        meta.append(f"{r.active_minutes}min active")
    return " · ".join(meta)


def format_resume_messages(file_path: str | None, db_path: Path) -> list[str]:
    """The card's prompts and reply, from the transcript or, once it's gone, its archive copy (A1 D5)."""
    with transcripts.readable(db_path, file_path) as path:
        ctx = last_messages(path) if path else records.LastMessages(user_prompts=(), last_assistant=None)
    lines: list[str] = []
    if ctx.user_prompts:
        lines.append("│")
        lines.extend(f"│  🧑 {p[:200].replace(chr(10), ' ')}" for p in ctx.user_prompts)
    if ctx.last_assistant:
        lines.append("│")
        lines.append(f"│  🤖 {ctx.last_assistant[:400].replace(chr(10), ' ')}")
    return lines


def format_resume_files(files: list[SessionFile]) -> list[str]:
    if not files:
        return []
    lines = ["│", "│  Files touched:"]
    lines.extend(f"│    {fr.op:12s}  {fr.path}" for fr in files[:8])
    return lines


def format_resume_entry(found: FoundSession, searcher: SessionSearch) -> str:
    """One session's "where did we leave off" card for `sessions resume` (N3,
    serves UC5)."""
    r = found.session
    title = r.title_display or r.title or "(unnamed)"
    lines = [f"\n╭─── {title} {'─' * max(1, 44 - len(title))}", f"│ {format_resume_meta(r)}"]
    lines.extend(format_resume_messages(r.file_path, searcher.db_path))
    lines.extend(format_resume_files(searcher.files_in_session(r.session_id)))

    summary = searcher.latest_compaction_summary(r.session_id)
    if summary:
        lines.append("│")
        lines.append(f"│  Last compaction summary: {summary.replace(chr(10), ' ')}")

    lines.append("│")
    lines.append(f"│  → {resume_command(r)}")
    lines.append(f"╰{'─' * 48}")
    return "\n".join(lines)
