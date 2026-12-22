---
name: session-index
description: Use when the user asks about past sessions, what they tried before, previous conversations, or wants to search their Claude Code history, measure effort, or synthesize across sessions.
version: 0.6.0
author: Lee Fuhr
contributors:
  - Craig Earley
tags:
  - session-search
  - session-history
  - analytics
  - memory
  - productivity
requires:
  - python3
  - uv
---

# Session index skill

You have access to a session index: a SQLite database with FTS5 full-text search across all Claude Code sessions, in every Claude environment on this machine. Use it whenever the user asks about past sessions, previous conversations, what they've tried before, where something lives, how they spent their time, or how sessions behaved.

**The user's interface is this conversation.** They ask naturally ("Didn't we discuss browser control recently?"), you translate to `sessions` CLI commands via Bash, and present results conversationally. They should never need to know the CLI syntax.

## Route the question

Most questions fall into one of six use cases. Pick the matching route, run the command, then follow up with `sessions context` or `sessions resume` as needed.

| The user asks… | Use case | Start with |
|---|---|---|
| "Find where you laid out options A, B and C", "what did we decide about X", "which project used FrontEgg?" | UC1: find something said or decided | `sessions "keywords"` then `sessions context <id> "keywords"` |
| "Where is my freshbooks plugin defined?", "when did we last touch setup-memory-workflow?" | UC2: where something lives, when it was last touched | `sessions files <path-substring>` |
| "What have I been working on this week?", "any activity 05-11 through 05-17?", "hours per project for billing" | UC3: activity and time reporting | `sessions activity …` |
| "Sessions where basic-memory wasn't consulted first", "churn when I used /doctor", "how did that /doctor session go?" | UC4: audit how sessions behaved | `sessions audit first-tool …`, `sessions friction …` |
| "Where did we leave off on X?", "what did we do yesterday?", "last work week?" | UC5: pick up where you left off | `sessions resume --project .` |
| "What filled my context?", "why did that session compact so early?", "which MCP server or skill eats the most context?" | UC6: what filled the context | `sessions footprint <id>`, `sessions footprint --by …` |
| "Why did that session go so wrong?", "is a hook getting in the way?", "what keeps getting denied?", "why did this session go better than that one?", "which skills did I stop using?" | UC6: how the setup behaved | `sessions postmortem <id>`, `sessions hooks …`, `sessions skills --retired` |

### UC1: find something Claude said or decided

Search covers the user's messages, Claude's replies, compaction summaries, and the transcripts of the subagents a session started. Extract the distinctive words from the question. Every word must match (AND), as a whole word: there is no prefix or fuzzy matching, so if nothing comes back, drop a word or try another spelling or form ("frontegg" won't match "FronteggProvider").

```bash
sessions "browser control"                        # both words, anywhere: user text, Claude's replies, summaries
sessions '"payload change" "schema change"'       # exact phrases: put double quotes inside single quotes
sessions "yq yaml" --claude                       # only Claude's replies
sessions "yq yaml" --mine                         # only the user's own messages
sessions "browser control" --context              # include conversation excerpts inline
sessions "browser control" -n 5                   # cap results (default 20)
```

Each hit shows the session ID prefix, title, date, `env:<name>`, project, and a snippet tagged `(assistant)` or `(summary)` when the match wasn't in the user's own text. A match in a subagent's transcript adds `↳ in subagent <type> <agent-id>: <task>` (its prompt is tagged `(prompt)`: Claude wrote it, so `--mine` never matches it), and `--context` shows that subagent's exchanges. Say which subagent found it when you report the hit. Then read the actual exchange:

```bash
sessions context <id-prefix> "payload"          # exchanges matching a term
sessions context <id-prefix>                    # all exchanges (-n to cap, default 10)
```

The 8-character prefix shown on a hit is almost always unique. If a prefix matches more than one session, the command exits 1 with `Ambiguous session ID '<prefix>' matches N sessions: ...`; retry with a longer prefix from that list.

### UC2: find where something lives, or when it was last touched

`sessions files` lists sessions that read or edited a path (substring match on the absolute or project-relative path), newest first:

```bash
sessions files setup-memory-workflow          # sessions that touched it, with op counts
sessions files freshbooks -n 50
sessions find --file time-worksheet           # same filter, session-list format
sessions files --session <id-prefix>          # everything one session touched
```

If the thing was discussed but never opened with Read/Edit/Write (e.g. "which repo did I build X in?"), fall back to search (UC1). For skills specifically: `sessions skills <name>` and `sessions find --skill <name>`.

### UC3: activity and time reporting

`sessions activity` reports **active** time (idle gaps over 15 minutes don't count), split across local calendar days, with session titles as evidence. Automated sessions (scratch `/tmp` runs, SDK/headless runs, near-empty sessions) are excluded by default.

```bash
sessions activity --week                                 # last 7 days, per day
sessions activity --last-week                            # the 7 days before that
sessions activity --from 2026-05-11 --to 2026-05-17      # explicit range
sessions activity --week --by project                    # or --by day,project
sessions activity --week --project "time tracking"       # one project (by name; see note)
sessions activity --week --format md                     # table | csv | json | md | freshbooks
sessions activity --week --by day,project --format freshbooks   # Date, HH:MM, client/project, description CSV
```

Note: `activity --project` takes a project name substring. Don't pass `--project .` to `activity`; it is silently ignored there. Use the project's name instead (`sessions resume --project .` shows it).

For a broader overview, including breakdowns by environment, model, skill and MCP server:

```bash
sessions analytics --week          # or --month; --project <name|.>; --env <name>; --client <name>
sessions recent 20                 # last N sessions
sessions find --date 2026-12-10    # one day; also --week, --days N
```

Token usage and cache-hit rate (estimated dollar cost only appears if `price_table` is set in config):

```bash
sessions cost --week --by model    # --by project | model | env | day; --month; --days N
```

### UC4: audit how sessions behaved

**Was X done at the start?** `audit first-tool` lists sessions where no tool call whose name contains `--match` appears among the first N tool calls:

```bash
sessions audit first-tool --match basic-memory --within 10 --project .
sessions audit first-tool --match basic-memory --within 5 --before-edit   # only calls before the first file edit
```

`--project` takes a name substring or `.` for the current folder. MCP tool names look like `mcp__<server>__<tool>`, so `--match basic-memory` matches every basic-memory call.

**Where is there friction?** `sessions friction` counts, per project or per skill, the sessions with at least one interrupt, tool error, AskUserQuestion, or user correction:

```bash
sessions friction --by skill --days 30     # which skills/slash commands come with friction
sessions friction --by project --days 30
```

**How did a specific skill's sessions go?** Find them, then read them:

```bash
sessions skills /doctor                    # sessions that used it (slash commands keep the leading /)
sessions find --skill doctor --days 30
sessions context <id-prefix>               # read the session, then judge it yourself
```

**basic-memory overhead:** `sessions report memory --days 30` (call count, share of tool calls, and how many came early; `--within K` sets "early").

**What did a session's subagents do?** `sessions agents <id-prefix>` lists them as a tree (each under the agent that started it) with type, task, tool calls, minutes, tokens and how each ended (`finished`, `stopped`, `failed`, `completion not observed`). Offer it when the user asks what agents, reviewers or teammates a session ran, why a session's token use was high, or which subagent failed; `sessions search agents` searches for the word.

**Counting subagents' work.** `cost`, `friction`, `tools`, `skills`, `files`, `footprint --by`, `hooks` and `find --file` count only sessions' own transcripts by default. Add `--agents` to count each subagent's tokens, calls, file touches and signals as its session's (session counts, filters and `--by` buckets still go by the session). Use it when the question is about total work or spend ("how many tokens did I really use", "did anything touch this file"), and say which you ran. Time (`activity`, `analytics`) never counts subagents: their time overlaps the session's.

For order-of-events questions these don't cover, query `session_events` directly (see Raw SQL below).

### UC5: where did we leave off

If the user's memory workflow says to check basic-memory first, do that first; use the session index to fill gaps or when memory has nothing.

```bash
sessions resume --project .                  # last 3 sessions for the current folder's project
sessions resume --project . --branch oauth   # on one git branch
sessions resume --project "time tracking" -n 5
```

Each card shows the title, date, environment, active minutes, the last few user prompts, Claude's last reply, files touched, the latest compaction summary, and the exact command to resume. For "what did we do yesterday / last week" across all projects, use `sessions find --date <YYYY-MM-DD>` or `sessions activity --week --by day,project` (UC3), then `sessions resume --project <name>` on the projects that matter.

### UC6: what filled the context

**One session:** `sessions footprint <id-prefix>` lists turns (API calls) with context size, growth, the estimated growth its pieces don't explain, and the largest piece added; then the largest pieces per segment between compactions. By default it lists the 20 turns that grew most plus every drop; `--all` lists every turn, `--top N` sets pieces per segment.

**Across sessions:** rank pieces by group, largest first:

```bash
sessions footprint --by tool --month      # --by kind | tool | mcp | skill | reminder | hook | tool_def
sessions footprint --by mcp --days 30     # MCP results by server
sessions footprint --by skill --agents    # subagents' pieces too, as their sessions'
```

When presenting, say three things the output also says: token columns marked `~` are estimates (bytes over `footprint_bytes_per_token`, default 2.5) while context sizes are exact; a piece counts once, when added, though every later request resends it until a compaction, so a 20k-token system prompt and tool definitions weigh more than one row suggests; and transcripts from before Claude Code 2.1.322 don't record the system prompt or tool definitions, so their growth shows as unexplained. A session indexed before the footprint existed shows none until re-indexed (`sessions index --session <id>`).

### UC6: how the setup behaved

**One session:** `sessions postmortem <id-prefix>` covers the session and its subagents: skills in order, MCP calls by server, hooks, every block and denial in order, friction, context and compactions.

**Two sessions, one good and one bad:** run `postmortem` on both and compare section by section. Name what differs (a skill that loaded in one only, a hook that blocked in one, an early compaction) and quote the lines that show it. If nothing in the setup differs, say so; the cause may be the task or the prompts.

**Across sessions:**

```bash
sessions hooks --month                       # each hook: runs, context, blocks, errors
sessions hooks --name PreToolUse --agents    # one event or hook: its sessions, and the commands that blocked or failed
sessions skills --retired                    # used before, no definition on disk now
```

When presenting:
- A block's script is known only when the transcript names it. For `script not recorded`, name the hook (`PreToolUse:Bash`), not a guess at the script.
- `→ interrupt` or `→ correction` after a block is a sign it misled the agent, not proof.
- `Commands that failed` are hooks that crashed or timed out. The tool call usually went ahead, so a guard that fails this way isn't guarding: point it out.
- `denied by unapproved` means a command needed an approval and no one was there to give it, common in subagents.
- `--retired` can list a command that a plugin's code adds.

For questions about the setup as it is now, Claude Code's own commands are better: `/context` (what fills this session), `/hooks` (what is configured), `/skill-doctor` or `/doctor` (installed skills that go unused).

## Environments

Sessions come from every Claude Code config directory on this machine. Each is labelled `env:<name>` in results:

| Label | Config directory |
|---|---|
| `env:claude` | `~/.claude` (the default) |
| `env:bedrock` | `~/.claude-bedrock` |
| `env:personal` | `~/.claude-personal` |
| `env:work` | `~/.claude-work` |

`--env` on `recent`, `find` and `analytics` takes the **name from the `env:<name>` label exactly**, a config directory path, or `current`:

```bash
sessions recent --env personal
sessions find --week --env bedrock
sessions analytics --week --env work
sessions recent --env claude             # the default environment (~/.claude) only
sessions recent --env current            # the environment in CLAUDE_CONFIG_DIR
sessions recent --env ~/.claude-work     # a directory, matched exactly
```

An unknown name exits 1 and lists the known ones. `sessions cost --by env` breaks token usage down per environment.

An environment is only indexed if it's in the configured projects directories (see Installation). If `projects_dirs` in config leaves one out, its older rows stay in the database but aren't updated.

## Resume commands

A session can only be resumed from its own working folder and its own environment. `sessions resume` prints the exact command; copy it verbatim:

```bash
cd <cwd> && CLAUDE_CONFIG_DIR=/Users/<you>/.claude-<env> claude --resume <session-id>   # bedrock, personal, work
cd <cwd> && claude --resume <session-id>                                               # default ~/.claude
```

Search, `find` and `recent` results print only `claude --resume <id>`, which is incomplete outside the default environment. When citing one of those sessions, build the full command from its `cwd` and `source_env`:

```bash
sqlite3 ~/.session-index/sessions.db "SELECT cwd, source_env FROM sessions WHERE session_id LIKE '<id-prefix>%'"
```

`CLAUDE_CONFIG_DIR` is `source_env` without the trailing `/projects`; leave it out when that is `~/.claude`.

## Synthesis ("what worked?", "what have I tried?")

When the question spans several sessions:

1. Search: `sessions "topic" -n 10`
2. For the top 3–5 results, pull context: `sessions context <id> "topic" -n 3`
3. Spawn a subagent with the **Agent** tool, using a small, fast model (e.g. `model: "haiku"`), and pass it the excerpts to answer:
   - What approaches were tried?
   - What worked, and what failed?
   - Recurring patterns?
   - Current state?
4. Present the synthesis conversationally, with a full resume command for each source session (see Resume commands).

This runs in-session; no API key is needed.

## Present results conversationally

Don't dump raw CLI output. Summarize:

- "You discussed browser control in 3 sessions last week, two in env:personal…"
- "The approach that worked was…"
- Give full resume commands so they can jump back in
- Quote key exchanges when context matters

## Raw SQL

When a question needs something the CLI doesn't expose, query the database directly. Run `SELECT` statements only; never write to it (the indexer owns it, and some topic rows can't be rebuilt).

```bash
sqlite3 ~/.session-index/sessions.db "<query>"
```

(`sqlite3 -readonly` can fail to open this WAL-mode database, so don't use it.) The path is `~/.session-index/sessions.db` unless overridden by `SESSION_INDEX_DB` or `db_path` in `~/.session-index/config.json`. Child tables join on `session_id`. That column also holds subagents' rows, under the key `<session_id>/<agent_id>`: join `sessions`, or add `session_id IN (SELECT session_id FROM sessions)`, to keep sessions' own rows only, and map a subagent's rows to its session through `session_subagents`.

| Table | What it holds |
|---|---|
| `sessions` | One row per session transcript: `title_display`, `start_time`/`end_time`, `active_minutes`, `active_days`, `source_env`, `cwd`, `git_branch`, `project_id`, `project_name`, `model`, `exchange_count`, `has_compaction`, `is_automated`, friction counts (`interrupts`, `tool_errors`, `ask_user_questions`, `corrections`) |
| `projects` | One row per project, keyed by `project_id` (the lowercased full path of the session's git root, else of its working folder); `name`, `first_seen`, `last_seen` |
| `session_topics` | Point-in-time topic timeline; `source` is `hook_periodic`, `hook_precompact`, `hook_postcompact`, `hook_session_end` or `compaction_summary` |
| `session_tools` | Per-session tool-use counts (`tool_name`, `use_count`); MCP tools are `mcp__<server>__<tool>` |
| `session_agents` | Per-session subagent counts by `agent_name` (subagent type) |
| `session_skills` | Per-session skill use: `skill_name`, `source` (`tool` or `slash`; slash names keep the leading `/`), `use_count` |
| `session_models` | Per-session, per-model message counts and token usage (input, output, cache creation, cache read) |
| `session_files` | Files read or edited: `path`, `rel_path`, `op` (Read/Edit/Write/MultiEdit/NotebookEdit), `count`, `first_ts`, `last_ts` |
| `session_activity` | Active minutes per session per local calendar day (`local_date`, `active_minutes`) |
| `session_events` | Ordered event log: `seq` (order), `ts`, `kind` (`user`, `slash`, `interrupt`, `tool`, `agent`, `skill`, `compact`, `error`, and for a failed call a hook blocked or a permission check denied, `hook_block` or `denied`), `name`, `detail` (≤100 chars) |
| `session_subagents` | One row per subagent transcript: `agent_key` (`<session_id>/<agent_id>`), `session_id`, `parent_agent_id`, `agent_type`, `team_name`, `description`, `prompt`, start/end, `active_minutes`, friction counts, `ended` |
| `session_turns` | One row per API call (`turn`, from 1): `ts`, `model`, `input_tokens`, `cache_read_tokens`, `cache_creation_tokens` (their sum is the context size), `output_tokens` |
| `session_footprint` | One row per piece the model was sent, in order (`seq`): the `turn` it went into, `kind` (`system`, `tool_def`, `prompt`, `tool_result`, `mcp_result`, `skill`, `reminder`, `hook`, `compaction`, `assistant`, `other`), `name`, `size` in bytes |
| `session_hooks` | One row per hook run, in order (`seq`): `ts`, `hook_event`, `hook_name`, `outcome` (`ran`, `context`, `message`, `blocked`, `error`, `cancelled`, `stopped`), `command`, `exit_code`, `duration_ms`, `message` |
| `session_guardrails` | One row per hook block or permission denial, in order (`seq`): `event_seq` (its `session_events.seq`), `ts`, `kind` (`hook_block`, `denied`), `hook_name`, `command`, `tool`, `source`, `followed_by`, `message` |
| `session_content` | FTS5 full-text index, one row per `(session_id, role)`, `role` in `user`/`assistant`/`summary`; query with `MATCH` |
| `format_observations` | Transcript-format values seen (`kind` in `type`/`subtype`/`block`/`field`, `value`), per `cc_version`, with `first_seen`, `last_seen` and `sample_session_id`; rows are never deleted |
| `format_reviews` | Values acknowledged with `sessions doctor format --ack` (`kind`, `value`, `acked_at`), across every version |

Recipes:

```sql
-- the first 5 events of a session
SELECT seq, kind, name, detail FROM session_events
WHERE session_id LIKE 'a5b111c6%' ORDER BY seq LIMIT 5;

-- sessions where /doctor ran and a tool error followed it
SELECT DISTINCT e1.session_id FROM session_events e1
JOIN session_events e2 ON e2.session_id = e1.session_id AND e2.seq > e1.seq
WHERE e1.kind = 'slash' AND e1.name = '/doctor' AND e2.kind IN ('error', 'hook_block', 'denied');

-- active hours per environment this month
SELECT source_env, ROUND(SUM(active_minutes) / 60.0, 1) AS hours FROM sessions
WHERE start_time >= date('now', 'start of month') AND COALESCE(is_automated, 0) = 0
GROUP BY 1 ORDER BY 2 DESC;
```

## Other commands

```bash
sessions topics <id-prefix>        # topic timeline for one session
sessions tools [name]              # top tools, or sessions that used one (--agents: subagents' calls too)
sessions agents <id-prefix>        # a session's subagents as a tree
sessions footprint <id-prefix>     # what filled a session's context (--by <group> across sessions)
sessions postmortem <id-prefix>    # how a session's setup behaved
sessions stats                     # database overview
sessions index                     # index new/changed sessions (runs automatically on first use)
sessions index --session <id>      # re-index one session
sessions doctor format             # "has Claude Code's transcript format changed?": values the parser doesn't know yet
```

`sessions doctor format` lists entry types, subtypes, content blocks and fields that the index has seen in transcripts but that aren't on its known list. Each value comes with the Claude Code version and date it first appeared and a sample session to open with `sessions context <sample>`. Don't run `--ack` on the user's behalf; acknowledging values is their call. Nothing announces new values, so when the user mentions upgrading Claude Code or odd parsing results, offer to run it.

`recent`, `find`, search (`sessions "<query>"`), `files <path>`, `resume`, `analytics`, `activity`, `cost`, `friction`, `footprint --by`, `hooks`, `audit first-tool` and `report memory` all accept `--include-automated` to bring back the scratch, SDK and near-empty sessions they leave out by default.

## Installation

```bash
uv tool install git+https://github.com/cearley/claude-session-index
```

The first run of any command indexes all existing sessions.

**Multiple Claude environments** are discovered automatically: sibling `~/.claude-*/projects` directories are indexed alongside the default `~/.claude/projects`. To index a different set, set `SESSION_INDEX_PROJECTS` to a colon-separated list of `projects/` directories, or add `projects_dirs` (a list) to `~/.session-index/config.json`:

```bash
export SESSION_INDEX_PROJECTS=~/.claude-personal/projects:~/.claude-work/projects
```

The global `--projects-dir` flag is repeatable for one-off overrides:

```bash
sessions --projects-dir ~/.claude-personal/projects --projects-dir ~/.claude-work/projects index
```

## Data location

- **Database:** `~/.session-index/sessions.db`
- **Topics:** `~/.claude/session-topics/`
- **Config:** `~/.session-index/config.json` (optional)
