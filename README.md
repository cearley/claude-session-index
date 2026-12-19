# Claude session index

**Every Claude Code session you've ever had, searchable in under a second.**

You've built things across hundreds of sessions. Solved problems, hit walls, found workarounds. But sessions disappear into `~/.claude/projects/` as unlabeled JSONL files — thousands of them, unsearchable, forgettable. This tool indexes them all into a fast SQLite database with full-text search, conversation retrieval, and analytics. Ask Claude about past sessions directly -- the session-index skill handles cross-session synthesis in-session, no separate API key needed.

Ask "what did I try last time I debugged webhooks?" and get an actual answer.

**This is a fork** of [lee-fuhr/claude-session-index](https://github.com/lee-fuhr/claude-session-index) that adds **multi-environment support**: index sessions from multiple Claude Code home directories (e.g. work + personal) into one database, tagged and filterable with `--env`. See [Multiple Claude environments](#multiple-claude-environments). It also adds active-time, cost, friction, file-history, resume and tool-order audit commands on top of a richer schema — see [The CLI](#the-cli). Install via `uv tool install git+...` below, not `pip install claude-session-index` — that PyPI name still belongs to upstream.

---

## Quick start

```bash
uv tool install git+https://github.com/cearley/claude-session-index
```

(Not `pip install claude-session-index` — that name on PyPI is upstream's package, not this fork.)

Then install the Claude Code skill:

```bash
npx skills add cearley/claude-session-index
```

Or copy it manually:

```bash
cp skills/session-index/SKILL.md .claude/skills/session-index.md
```

That's it. The first time you ask a question, it auto-indexes all your existing sessions. After that, queries return in milliseconds.

---

## How it works (for you)

The interface is your Claude Code conversation. You ask questions naturally, Claude translates them into searches, and gives you conversational answers.

### "Didn't we discuss browser control recently?"

Claude searches your sessions, finds the matches, and tells you:

> You discussed browser control in 3 sessions last week. The most relevant was on Jan 18 where you figured out that synthetic MouseEvent dispatch bypasses the framework's event handling. The key insight was that the submit button was a `<div>`, not a `<button>`.
>
> → `claude --resume a5b111c6-dca0-4ee9-b237-74b75baf13cd`

### "What have I tried for form automation? What actually worked?"

Claude searches across sessions, extracts the relevant conversations, and synthesizes:

> **Approaches tried:** element.click() → failed (framework intercepts). Coordinate-based clicking → failed (dynamic elements). Synthetic MouseEvent dispatch → success.
>
> **What worked:** Native OS-level clicking for all button interaction. Persistent browser profiles for session continuity.
>
> **What failed:** All JavaScript-based clicking — the framework intercepts and blocks it.
>
> Sources: 5 sessions spanning Jan 10–Feb 1
> → `claude --resume abc123...`
> → `claude --resume def456...`

### "How did I spend my week?"

> 89 sessions this week. 302 hours total.
>
> Windmill Labs: 2 sessions, 47h
> GridSync: 2 sessions, 17h
> NovaTech: 4 sessions, 7h
>
> Top tools: Bash (3,214), Read (2,126), Edit (1,718)
> Task agent usage up 142% from last week.

Every answer includes `claude --resume` links so you can jump straight back into any session.

---

## What it does under the hood

1. **Indexes** all your Claude Code sessions into SQLite with FTS5 full-text search
2. **Searches** by content, client, project, tool, agent, tag, or date — results in milliseconds
3. **Retrieves context** — actual conversation exchanges (user + assistant), not just metadata
4. **Analyzes** your usage — active time per day/project, tokens and cost, tool/skill/model trends, friction (interrupts, tool errors, corrections)
5. **Audits** tool-call order from an ordered event log — "did I search memory before editing?"
6. **Synthesizes** across sessions — "What approaches have I tried for X?" via an in-session subagent on a small, fast model (no extra API key)
7. **Tracks topics** live during sessions via Claude Code hooks

---

## The CLI

The skill handles the conversational interface. But if you want direct access from a terminal, everything goes through `sessions`:

```bash
# Search — just type what you're looking for
sessions "webhook debugging"
sessions "webhook" --context              # with conversation excerpts

# Browse a conversation
sessions context <id> "term"              # exchanges matching a term
sessions context <id>                     # all exchanges

# Analytics
sessions analytics                        # overall stats
sessions analytics --client "Acme"        # per-client
sessions analytics --week                 # sessions active in the last 7 days
sessions analytics --month                # sessions active in the last 30 days

# Time, cost and friction
sessions activity --week                  # active time per day (--by project, --format csv|json|md)
sessions activity --from 2026-12-01 --to 2026-12-15 --by day,project
sessions cost --month --by model          # tokens, cache-hit rate, est. cost (needs price_table)
sessions friction --by skill --days 30    # interrupts, tool errors, questions, corrections

# Where did we leave off?
sessions resume --project .               # latest sessions for the current folder
sessions resume --branch main

# Audits and reports (from the ordered event log)
sessions audit first-tool --match basic-memory --before-edit
sessions report memory --days 30          # basic-memory call share per session

# Cross-session synthesis isn't a CLI command -- ask Claude directly; the
# session-index skill searches, reads matching sessions, and synthesizes
# in-session via a subagent.

# Browse & filter
sessions recent 20                        # last N sessions
sessions find --client "Acme"             # filter by client
sessions find --tool Task --week          # filter by tool + date
sessions topics <session_id>              # topic timeline
sessions find --file indexer.py          # sessions that touched a file
sessions tools                            # top tools across sessions
sessions skills                           # skill/slash-command usage
sessions files indexer.py                 # when was this file last touched?
sessions files --session <id>             # files touched in one session
sessions stats                            # database overview

# Indexing
sessions index                            # index new/modified sessions
sessions index --backfill                 # re-index everything
sessions index --force                    # re-parse everything, ignoring hashes
sessions index --session <id>             # re-index one session
```

Period flags (`--week`, `--month`, `--days N`) on `find`, `analytics`, `cost`, `friction` and `report memory` keep sessions *active* in the last 7, 30 or N days: a session counts if its last activity falls after a cutoff computed in UTC, even if it started earlier. `--days` must be at least 1, and `--week` can't be combined with `--month` or `--days`. `activity` is different: its `--week`/`--last-week`/`--from`/`--to` are local calendar days.

`recent`, `find`, search, `files`, `resume`, `analytics`, `activity`, `cost`, `friction`, `audit` and `report` hide automated sessions (scratch dirs, SDK runs, near-empty sessions) by default; add `--include-automated` to see them. (`files --session <id>` names one session, so it always lists that session's files.)

`analytics` reports active time (idle gaps over `idle_gap_minutes` left out, as in `activity`) first, with wall-clock time in parentheses. `analytics`, `activity --by project`, `cost --by project` and `friction --by project` group by project identity (`project_id`), labelled with the project's name, so folders that resolve to the same project are one row. A project's identity is the full path of its git root (or of the working folder when there's no repo), so two different repos that are both called `api` stay two rows, both labelled `api`. To tell them apart, add a `project_names` entry keyed by the full path, for example `"/Users/me/clientA/api": "Client A API"`. Old databases move to these ids automatically the next time the index is written (`sessions index`, the LaunchAgent or the SessionEnd hook).

Plain text defaults to search — `sessions "webhook debugging"` just works, no subcommand needed.

### CLI output

Search results look like this:

```
🔍 3 results for "silent failure"

  ◆ a5b111c6 · (unnamed)
    2026-01-18 · my-project · 51 exchanges
    "...This was a silent failure - appeared to work but didn't..."
    → claude --resume a5b111c6-dca0-4ee9-b237-74b75baf13cd

  ◆ 7b22239e · (unnamed)
    2026-01-18 · my-project · 50 exchanges
    "...The phrase 'silent failure, which is the ultimate sin'
    captures the core requirement: systems must fail loudly..."
    → claude --resume 7b22239e-9f90-466f-ad92-849840b2a6fd
```

Conversation context shows the actual chat:

```
╭─── Build automation debugging ─────────────────
│ 2026-01-20 · my-project · 96 exchanges · 7min
│ → claude --resume a5b111c6-dca0-4ee9-b237-74b75baf13cd
╰────────────────────────────────────────────────

  ┌─ Jan 20, 19:14 ──────────────────────────────
  │
  │  🧑 Breakthrough session. Successfully submitted forms #32 and #33
  │     using synthetic MouseEvent dispatch to bypass the framework's
  │     event handling.
  │
  │  🤖 I'll process these findings. Let me search for existing patterns...
  │     [Grep: framework|zone\.js|MouseEvent|click]
  │     [Read: /path/to/automation/docs.md]
  │
  └────────────────────────────────────────────────
```

Tool calls get collapsed into readable one-liners — `[Read: path]`, `[Edit: path]`, `[Bash: command]`, `[Task: "description" → agent]` — so you can follow the conversation without drowning in JSON.

---

## Live topic tracking

Capture what you're working on during sessions via Claude Code hooks. Topics get indexed for search.

Add to `~/.claude/settings.json` (or merge with your existing hooks):

```json
{
  "hooks": {
    "UserPromptSubmit": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "session-topic-capture UserPromptSubmit"
          }
        ]
      }
    ],
    "PreCompact": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "session-topic-capture PreCompact"
          }
        ]
      }
    ],
    "PostCompact": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "session-topic-capture PostCompact"
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "session-topic-capture SessionEnd"
          }
        ]
      }
    ]
  }
}
```

Topics are captured every 10 real prompts (tool results don't count), before compaction, from the compaction summary after it, and at session end. The same block is in `hooks/settings-snippet.json`.

### Background indexing (macOS)

Keep the index fresh automatically:

```bash
./launchagent/install.sh
```

Resolves `which sessions` (the `uv tool`-installed entry point -- not system
Python, which can't import `session_index`) and installs/loads the LaunchAgent
pointed at it. Runs `sessions index` every 30 minutes, which only processes
new or modified sessions. Re-run `./launchagent/install.sh` any time the
`sessions` install path changes (e.g. after `uv tool install --reinstall .`).

---

## Configuration

Works out of the box with sensible defaults. All paths are configurable.

### Priority order

1. CLI flags (`--db-path`, `--projects-dir` (repeatable))
2. Environment variables (`SESSION_INDEX_DB`, `SESSION_INDEX_PROJECTS`, `SESSION_INDEX_TOPICS`)
3. Config file (`~/.session-index/config.json`)
4. `CLAUDE_CONFIG_DIR` (if set, derives default projects and topics paths)
5. Defaults

### Default paths

| What | Default location |
|------|-----------------|
| Database | `~/.session-index/sessions.db` |
| Sessions | `$CLAUDE_CONFIG_DIR/projects/` or `~/.claude/projects/` |
| Topics | `$CLAUDE_CONFIG_DIR/session-topics/` or `~/.claude/session-topics/` |
| Config | `~/.session-index/config.json` |

### Multiple Claude environments

If you run multiple Claude Code environments (e.g., `~/.claude-personal`, `~/.claude-work`), this tool finds them on its own — no shell integration or configuration needed. With nothing set, it globs `~/.claude-*/projects` alongside the default `~/.claude/projects` and indexes them all into one database.

To index a different set than what's on disk, override explicitly:

```bash
# Via environment variable (colon-separated)
export SESSION_INDEX_PROJECTS=~/.claude-personal/projects:~/.claude-work/projects

# Or via config file
{
  "projects_dirs": [
    "~/.claude-personal/projects",
    "~/.claude-work/projects"
  ]
}
```

Each session is tagged with an `env:<name>` label. Filter by environment using `--env`:

```bash
sessions recent --env personal         # sessions from ~/.claude-personal
sessions recent --env current          # sessions from $CLAUDE_CONFIG_DIR
sessions find --week --env work
sessions analytics --month --env work
```

`--env` takes the name from the label exactly (`claude` is the default `~/.claude`), a config directory path, or `current`. `--env current` resolves to `CLAUDE_CONFIG_DIR` at runtime — useful in shell aliases. An unknown name exits with the list of known ones.

### Optional config file

```json
{
  "projects_dirs": ["~/.claude-personal/projects", "~/.claude-work/projects"],
  "db_path": "~/.session-index/sessions.db",
  "topics_dir": "~/.claude/session-topics",
  "clients": ["Acme Corp", "Internal"],
  "project_names": {
    "-Users-me-projects-myapp": "My App"
  }
}
```

Single-path `"projects_dir"` still works for backward compatibility.

Each key has one type: `projects_dir`, `db_path`, `topics_dir` and `default_client` are strings; `projects_dirs` is a list of strings (or one string); `clients`, `exclude_projects` and `correction_patterns` are lists of strings; `project_names` maps strings to strings; `idle_gap_minutes` and `assistant_text_cap_chars` are whole numbers; `price_table` maps a model name or prefix to an object of rate names and numbers. A value of the wrong type is ignored, so the default applies, and `sessions` prints a line saying so, e.g. `sessions: ~/.session-index/config.json: ignoring "clients": expected a list of strings`. A file that can't be read, isn't valid JSON, or isn't a JSON object is ignored the same way. `null` counts as absent, and unknown keys are ignored. The topic-capture hook never prints these.

- **`clients`** — Optional. If provided, sessions are auto-tagged with matching client names. If empty, client detection is skipped.
- **`project_names`** — Optional. Maps Claude's directory-based project names to friendly labels. If empty, auto-generates from directory names. A key can also be a project's full path (its `project_id`, any case) or, for older configs, its lowercased short name.

---

## How it works (technically)

```
~/.claude/projects/          session-index              Your conversation
  ├── -project-a/              ┌──────────┐
  │   ├── abc123.jsonl ──────▶│ SQLite   │◀──── "Didn't we discuss X?"
  │   └── def456.jsonl ──────▶│ + FTS5   │◀──── "How'd I spend my week?"
  ├── -project-b/              └──────────┘◀──── "What worked for Y?"
  │   └── ghi789.jsonl ──────▶     │
  └── ...                          │
                                   ▼
                            sessions.db
                          ┌──────────────────┐
                          │ sessions         │  one row per JSONL file: metadata, active time, friction counts
                          │ projects         │  cwd-derived project identity, merged across envs
                          │ session_content  │  FTS5 full-text index
                          │ session_topics   │  live topic timeline
                          │ session_tools    │  tool usage counts per session
                          │ session_agents   │  subagent invocations
                          │ session_skills   │  skills and slash commands used
                          │ session_models   │  per-model message and token usage
                          │ session_files    │  files read/edited/written
                          │ session_activity │  active minutes per local day
                          │ session_events   │  ordered event log (prompts, tools, errors, compactions)
                          └──────────────────┘
```

See [`docs/DOMAIN.md`](docs/DOMAIN.md) for the full schema and its invariants.

The indexer parses JSONL files once, extracts metadata (timestamps, tools, agents, skills, models, files, events, topics), and stores everything in SQLite. FTS5 handles the full-text search. Context retrieval reads JSONL on-demand — only the files you ask about.

## Tech stack

- **Python 3.10+** — stdlib only, no dependencies
- **SQLite + FTS5** — fast full-text search, no server needed

---

## Requirements

- Python 3.10+
- Claude Code (the sessions to index)
- That's it. No server, no database setup, no API keys for core features.

---

Originally built by [Lee Fuhr](https://leefuhr.com). This fork is maintained by [Craig Earley](https://github.com/cearley).
