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
8. **Archives** every session's files as byte-exact gzip copies, so they outlive Claude Code's cleanup (see [The raw archive](#the-raw-archive))
9. **Notices format drift** — new entry types, fields and content blocks in Claude Code's transcripts, per version (see [Format drift](#format-drift))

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
sessions cost --agents                    # ...with subagents' tokens added to their sessions'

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
sessions tools --agents                   # ...counting the calls subagents made too
sessions skills                           # skill/slash-command usage
sessions files indexer.py                 # when was this file last touched?
sessions files --session <id>             # files touched in one session
sessions agents <id>                      # the subagents a session started, as a tree
sessions footprint <id>                   # what filled a session's context, turn by turn
sessions footprint --by tool --month      # the largest tool results across sessions (kind, mcp, skill, ...)
sessions postmortem <id>                  # how a session's setup behaved: skills, hooks, blocks, context
sessions hooks --month                    # what each hook did: runs, blocks, errors
sessions hooks --name PreToolUse:Bash     # ...one hook's sessions, and the commands that blocked or failed
sessions skills --retired                 # skills used before that have no definition on disk now
sessions stats                            # database overview

# Indexing
sessions index                            # index new/modified sessions
sessions index --backfill                 # re-index everything
sessions index --force                    # re-parse everything, ignoring hashes
sessions index --session <id>             # re-index one session

# The raw archive
sessions archive status                   # sessions, files, sizes, and what needs attention
sessions archive verify                   # check every copy (--recompress, --repair)

# Has Claude Code's transcript format changed?
sessions doctor format                    # values seen in transcripts that aren't on the known list
sessions doctor format --all              # ...and the ones already acknowledged
sessions doctor format --ack [VALUE ...]  # mark every listed value (or only the named ones) reviewed
```

Period flags (`--week`, `--month`, `--days N`) on `find`, `analytics`, `cost`, `friction`, `footprint --by`, `hooks` and `report memory` keep sessions *active* in the last 7, 30 or N days: a session counts if its last activity falls after a cutoff computed in UTC, even if it started earlier. `--days` must be at least 1, and `--week` can't be combined with `--month` or `--days`. `activity` is different: its `--week`/`--last-week`/`--from`/`--to` are local calendar days.

`recent`, `find`, search, `files`, `resume`, `analytics`, `activity`, `cost`, `friction`, `footprint --by`, `hooks`, `audit` and `report` hide automated sessions (scratch dirs, SDK runs, near-empty sessions) by default; add `--include-automated` to see them. (`files --session <id>` names one session, so it always lists that session's files.)

`analytics` reports active time (idle gaps over `idle_gap_minutes` left out, as in `activity`) first, with wall-clock time in parentheses. `analytics`, `activity --by project`, `cost --by project` and `friction --by project` group by project identity (`project_id`), labelled with the project's name, so folders that resolve to the same project are one row. A project's identity is the full path of its git root (or of the working folder when there's no repo), so two different repos that are both called `api` stay two rows, both labelled `api`. To tell them apart, add a `project_names` entry keyed by the full path, for example `"/Users/me/clientA/api": "Client A API"`. Old databases move to these ids automatically the next time the index is written (`sessions index`, the LaunchAgent or the SessionEnd hook).

`cost`, `friction`, `tools`, `skills`, `files`, `footprint --by`, `hooks` and `find --file` count sessions' own transcripts; add `--agents` to also count the subagents they started ([Subagents](#subagents) below). On `find`, only `--file` follows `--agents`.

Plain text defaults to search — `sessions "webhook debugging"` just works, no subcommand needed. A search whose first word is a command name (`agents`, `archive`, `doctor`, `index`, ...) needs `sessions search`: `sessions search doctor appointments`, `sessions search agents`.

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

## The raw archive

Claude Code deletes old session files, and the index can only re-parse or show what's still on disk. So the index keeps its own copy: every session's transcript, plus every file in its `<session>/` sidecar folder (`subagents/`, `tool-results/` and the rest), each gzipped separately and byte for byte. The per-project `memory/` folders aren't copied. Copies live under `~/.session-index/archive/<env>-<hash>/<project-dir>/` (folders `0700`, files `0600`, since transcripts hold whatever you pasted). Source files are never changed or deleted.

**When copies are made:**
- **Every index pass** (`sessions index`, `--backfill`, `--force`, the first-run backfill and the LaunchAgent) copies any file that is new or whose size or modified time changed. A transcript that grew gets only its new bytes appended to its copy; a file that was rewritten gets a fresh copy; a transcript that shrank keeps its old copy.
- **The SessionEnd and PreCompact hooks** start a copy of their own session in the background and return at once, in case no pass runs before Claude Code's cleanup. SessionEnd copies the transcript and its sidecar folder; PreCompact copies the transcript only. Failures go to `<archive_dir>/.copy-errors.log`, and the next pass retries.

**Reads fall back to the archive.** Once a session's transcript is gone, `sessions context` and `sessions resume` read its copy, and a re-parse (`sessions index --force`, a new parser version, or `sessions index --session <id>`) rebuilds the session's rows from it. Search never needed the transcript. A session with neither a transcript nor a copy keeps the rows it last had.

**Commands:**
- `sessions archive status` — sessions and files archived, raw and compressed size, sessions with no source left, shrunk transcripts, sessions archived more than once, indexed sessions with neither a source nor a copy, and the copy-errors count with the latest line.
- `sessions archive verify` — decompresses each copy, checks it against its recorded checksum, and compares it with its source when that is still there unchanged (a source that changed since is "pending", not a mismatch). Prints each problem and a summary, and exits 1 if any copy is mismatched, unreadable or missing (with `--repair`, only if one is still flagged afterwards; also if a `--recompress` fails). It doesn't change the archive unless you add:
  - `--recompress` — rewrite each copy built from several appends as one, with identical bytes;
  - `--repair` — make a fresh copy of each flagged file whose source is still there unchanged (the others stay flagged).

Both work on a database the indexer hasn't upgraded yet (they report an empty archive), and neither changes the schema.

**Disk use.** The archive grows with your sessions and is never trimmed unless you set `archive_keep_days` (below). `sessions archive status` shows its size; `archive_dir` moves it. The first index pass after upgrading copies every session file on disk, so it takes longer than usual; later passes only check sizes and times.

Measured on one machine (December 2026, gzip level 6): the first pass copied 1.2 GB (1,972 files from 496 sessions)
into 313 MB, 3.9× smaller, in about 30 seconds.

## Subagents

A session's subagents (the `Agent`/`Task` tool, forked skills, a team's teammates) write transcripts of their own,
in `<session>/subagents/agent-<id>.jsonl` beside the session's. The index reads each one as a *child* of its
session: it is indexed, re-parsed and archived with its session, so a child whose file is gone keeps its rows,
and a session rebuilt from its archive copy rebuilds its children too. Claude Code's own helper agents (prompt
suggestions, compaction, side questions) are skipped.

`sessions agents <id>` lists them as a tree, each under the agent that started it, with its type, task, tool
calls, active minutes, tokens and how it ended:

```
Find where the transcript parser lives, then draft the onboarding copy. (5ab0c0de-0000-4000-8000-0000000000a2)
  Explore · Find the parser · 4 tools · 2m · 375 tokens · finished
    general-purpose · Nested lookup · 1 tools · 2m · 150 tokens · finished
  skill:review · auth.py · 0 tools · 2m · 75 tokens · finished
  general-purpose · Rewrite the intro · 0 tools · 2m · 75 tokens · stopped
  general-purpose [team ux] · Draft the copy · 0 tools · 2m · 75 tokens · completion not observed
  general-purpose · Check the links · 0 tools · 2m · 75 tokens · failed
```

**Search covers subagent transcripts.** A match in one shows its session, once, with a line saying which agent
matched; `--context` shows that agent's exchanges. A child's prompt was written by Claude, so it is tagged
`(prompt)` and never matches `--mine`.

```
  ◆ 5ab0c0de · Find where the transcript parser lives, then draft the onboarding c...
    2026-11-02 · demo project · 1 exchanges · 13min
    "Review auth.py for bugs." (prompt)
    ↳ in subagent skill:review a4f0004: auth.py
```

**Children aren't sessions.** They never count as sessions, in `recent`, `find`, `stats` or the session counts of
any report, and their time is never added to `activity` or `analytics` (it overlaps the session's). Totals of
what was done (`cost`, `friction`, `tools`, `skills`, `files`, `find --file`) leave them out unless you add
`--agents`, which counts each child's tokens, calls, file touches and signals as its session's. Filters, periods
and `--by` buckets still go by the session.

The first index pass after upgrading re-parses every session with a transcript or an archive copy and indexes
its children (measured: 543 sessions and 616 children in 41 s). Until then, `sessions agents` finds none and
search finds sessions only.

**Going back to an older release:** it would count the child rows in some totals (`tools`, `stats`). Remove them
first: `DROP TABLE session_subagents;` and, on each of `session_tools`, `session_agents`, `session_skills`,
`session_models`, `session_files`, `session_activity`, `session_events` and `session_content`, `DELETE FROM
<table> WHERE session_id LIKE '%/%';`.

## Context footprint

`sessions footprint <id>` shows what filled a session's context. Each turn (one API call) shows its context
size, which comes from the transcript's own token counts. It also shows how much the context grew and the
largest piece added on that turn. A *piece* is one thing the model was sent: the system prompt, a tool
definition, a prompt, a tool or MCP result, a skill body, a `<system-reminder>`, hook output, a compaction
summary, or Claude's own previous reply. After the table, a list of the largest pieces is printed once per
*segment*. Segments are split wherever the context shrank, which is usually a compaction. (The session's title
line is left out of this example.)

```
Columns marked ~ are estimates, at 2.5 bytes per token; context sizes are from usage.
Pieces count once, on the turn they were added, not on every turn that resends them.
Turns: 6 · peak 66,800 · final 11,700 · compactions 1

Turn  Time                Context     Growth  ~Unexplained  Largest piece
   1  2026-12-21 10:00     14,200     14,200         2,317  system (~7,560)
   2  2026-12-21 10:00     53,100     38,900           482  tool_result Bash (~38,400)
   3  2026-12-21 10:00     58,300      5,200           381  mcp_result mcp__basic-memory__bm_search (~4,800)
   4  2026-12-21 10:00     66,800      8,500           488  tool_result Read (~8,000)
   5  2026-12-21 10:00      9,900    -56,900                compaction (~24)
   6  2026-12-21 10:00     11,700      1,800           189  tool_result Bash (~1,600)

Top pieces, turns 1-4:
  tool_result Bash                              1 piece         96,000 B  ~38,400
  tool_result Read                              1 piece         20,000 B  ~8,000
  system                                        1 piece         18,900 B  ~7,560
  ...
```

Pieces are measured in bytes. The token columns, marked `~`, are estimates: bytes divided by
`footprint_bytes_per_token`, which defaults to 2.5. *Unexplained* growth is the part of a turn's growth that its
pieces don't account for. Thinking and images fill it. So do the system prompt and tool definitions in
transcripts from before Claude Code 2.1.322, which don't record them.

A piece is counted once, on the turn it was added. The model is sent it again on every later turn until a
compaction drops it, so a large system prompt costs more than its single row suggests. The table lists the 20
turns that grew most, plus every turn where the context shrank; `--all` lists every turn. `--top N` sets how
many pieces each segment lists (default 10).

`sessions footprint --by kind|tool|mcp|skill|reminder|hook|tool_def` ranks pieces across sessions. Each row
shows a group's total bytes, estimated tokens, number of pieces, and how many sessions they came from. `mcp`
groups results by MCP server. `--week`, `--month` and `--days N` keep only sessions active in that window, and
automated sessions are left out unless you add `--include-automated`, the same as for `cost`. `--agents` adds
subagents' pieces, counted under the session that started them, and `--top N` sets how many rows are shown
(default 20). The flags for one form can't be used with the other. A session indexed before this release has
no footprint until it's re-parsed. The first index pass after upgrading does that for every session whose
transcript is still on disk or in the archive.

## Setup post-mortems

When a session goes badly, the cause is often the setup: a hook that blocked the right command, a permission rule that
denied a tool, a skill that never loaded.

`sessions postmortem <id>` puts what the index knows about that on one page, for the session and its subagents: skills
in the order they loaded, MCP calls by server, what each hook did, every block and denial in order with what the user
did next, friction counts, context size and compactions. Run it on a good session and a bad one to compare them.

```
Guardrails
  2026-12-01 09:04  Bash blocked by PreToolUse:Bash [bash "json-guard.sh"] → interrupt: BLOCKED: use the Edit tool
  2026-12-01 09:08  Edit denied by classifier: Permission for this action was denied by the Claude Code auto mode …
  Total: 1 hook block, 1 denied by classifier
  Other failed results: Bash ×2
```

A denial's source is `user`, `classifier` (auto mode), `rule` (a permission rule), `unapproved` (the command needed an
approval no one gave), `safety` (a built-in check), `mode` or `other`. Before Claude Code 2.1.322 only the result's
text tells them apart, so fewer are recognized.

`sessions hooks` shows each hook across sessions: runs, context added, blocks, errors, and how many blocks an
interrupt or correction followed (a sign the block misled the agent, not proof). `--name` takes a hook
(`PreToolUse:Bash`) or an event (`PreToolUse`) and adds its newest sessions and the commands that blocked or failed.
Claude Code doesn't always record which script blocked; those show as `script not recorded`.

`sessions skills --retired` lists skills and slash commands you used before that have no definition now: not in a
config directory, an installed plugin, a project they were used in, or Claude Code's built-in list
(`session_index/builtin_commands.txt`). Commands a plugin's code adds can show up there though they still exist.

The first index pass after upgrading re-parses every session once to record this, from the archive if the transcript
is gone.

## Format drift

The parser reads Claude Code's transcript format, which changes without notice: new entry types, new fields, new kinds of content block. Every parse records which of these each transcript holds, per Claude Code version, so a change is noticed instead of silently missed. `sessions doctor format` lists the values that aren't on the index's known list (`session_index/format_known.txt`, shipped with the package):

```
Format drift: 2 values are not in the known list.
Observed 537 of 1,838 indexed sessions (the rest have no source or archive copy, or weren't re-indexed since upgrading).

KIND   VALUE                      FIRST SEEN  VERSION  SAMPLE
field  assistant.reasoningMode    2026-12-14  2.1.358  0c1d2e3f
type   tool-sandbox (+14 fields)  2026-12-18  2.1.360  a5b111c6

Look at a sample with `sessions context <sample>`, then mark them reviewed: sessions doctor format --ack
```

Nothing announces new values (Claude Code doesn't show a SessionEnd hook's output, except as a hook error), so run `sessions doctor format` after upgrading Claude Code.

- **What counts:** entry types; a `system` entry's subtype and an `attachment` entry's attachment type; content-block types; and field names, per entry type: top-level keys, and the keys of `message` and `message.usage`. Nothing deeper. A new entry type is one row, with its fields and blocks counted on it.
- **VERSION** is the earliest Claude Code version the value was seen in, and **SAMPLE** the session that saw it last.
- **`--ack`** marks every listed row reviewed, in every Claude Code version, now and later; `--ack VALUE ...` marks only the named rows (write `kind:value` when a value alone is ambiguous). Acknowledging a type covers the fields and blocks recorded under it so far; one that appears later is listed again. A name that isn't a listed row acknowledges nothing and exits 1.
- **`--all`** adds the acknowledged values, with the date of each acknowledgement.
- **Coverage.** Observations start with this release's parser, so the first index pass after upgrading re-parses every session that has a transcript or an archive copy. Sessions with neither can't be observed, which the Observed line counts.

The listing opens the database read-only, and neither it nor `--ack` changes the schema: on a database the indexer hasn't upgraded yet, both say there are no observations yet (`--ack` exits 1).

---

## Configuration

Works out of the box with sensible defaults. All paths are configurable.

### Priority order

1. CLI flags (`--db-path`, `--projects-dir` (repeatable))
2. Environment variables (`SESSION_INDEX_DB`, `SESSION_INDEX_PROJECTS`, `SESSION_INDEX_TOPICS`, `SESSION_INDEX_ARCHIVE`)
3. Config file (`~/.session-index/config.json`)
4. `CLAUDE_CONFIG_DIR` (if set, derives default projects and topics paths)
5. Defaults

### Default paths

| What | Default location |
|------|-----------------|
| Database | `~/.session-index/sessions.db` |
| Sessions | `$CLAUDE_CONFIG_DIR/projects/` or `~/.claude/projects/` |
| Topics | `$CLAUDE_CONFIG_DIR/session-topics/` or `~/.claude/session-topics/` |
| Archive | `~/.session-index/archive/` |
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

Each key has one type: `projects_dir`, `db_path`, `topics_dir`, `archive_dir` and `default_client` are strings; `projects_dirs` is a list of strings (or one string); `clients`, `exclude_projects` and `correction_patterns` are lists of strings; `project_names` maps strings to strings; `idle_gap_minutes` and `assistant_text_cap_chars` are whole numbers; `footprint_bytes_per_token` is a number greater than 0; `archive_keep_days` is a whole number of 1 or more (`0`, a negative number or `true` is ignored, so copies are kept forever); `price_table` maps a model name or prefix to an object of rate names and numbers. A value of the wrong type is ignored, so the default applies, and `sessions` prints a line saying so, e.g. `sessions: ~/.session-index/config.json: ignoring "clients": expected a list of strings`. A file that can't be read, isn't valid JSON, or isn't a JSON object is ignored the same way. `null` counts as absent, and unknown keys are ignored. The topic-capture hook never prints these.

- **`clients`** — Optional. If provided, sessions are auto-tagged with matching client names. If empty, client detection is skipped.
- **`archive_dir`** — Optional. Where [the raw archive](#the-raw-archive) keeps its copies (default `~/.session-index/archive`; `SESSION_INDEX_ARCHIVE` overrides it). Copies are recorded relative to it, so a moved or emptied archive is refilled on the next index pass from the files still on disk.
- **`archive_keep_days`** — Optional; by default copies are kept forever. When set, each index pass deletes the copies of a session whose transcript is gone and whose last activity (the later of its end time and its transcript's last modification) is more than that many days ago. Its index rows stay. Pruning errs on the side of keeping:
  - a session with its transcript still on disk is never pruned, and each environment is judged on its own;
  - a projects dir that can't be reached, or holds no transcripts at all (an unmounted volume, a sync gap), is skipped whole;
  - a session whose whole project folder is gone is skipped (Claude Code's cleanup deletes transcripts and leaves the folder);
  - a missing `archive_dir` skips pruning, and nothing outside `archive_dir` is ever deleted.

  A missing `archive_dir` and a session whose transcript is still on disk are skipped silently; the other skips
  are logged to `.copy-errors.log`, a line at a time, without repeating a line the log already holds.
- **`footprint_bytes_per_token`** — Optional (default 2.5). The ratio `sessions footprint` uses to turn bytes
  into estimated tokens. Across a survey of real transcripts, the median was about 2.15 bytes per token, but
  that figure includes thinking tokens, which have no bytes to measure, so the true ratio for text is somewhat
  higher.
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
                          │ session_subagents│  one row per subagent transcript, a child of its session
                          │ archive_files    │  one row per gzip copy in the raw archive
                          └──────────────────┘
```

See [`docs/DOMAIN.md`](docs/DOMAIN.md) for the full schema and its invariants.

The indexer parses JSONL files once, extracts metadata (timestamps, tools, agents, skills, models, files, events, topics), and stores everything in SQLite. FTS5 handles the full-text search. Context retrieval reads JSONL on-demand — only the files you ask about — and falls back to the archive copy when a file is gone.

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
