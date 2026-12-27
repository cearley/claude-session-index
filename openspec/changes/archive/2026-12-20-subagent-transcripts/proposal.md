# Proposal

## Why

A session that delegates work to subagents is only half indexed today. The parent transcript records that an
`Agent` call happened (`session_agents` counts them by type), but everything the subagent did is in its own
transcript, and the indexer never reads it:
- the tools it called;
- the files it touched;
- the tokens it spent;
- its replies.

So a term that appears only in a subagent's work can't be found, and `sessions cost` misses that spend. There's
also no way to see which agents a session started or whether they finished.

The scale is real. A read-only survey of the four environments on this machine (December 2026) found 972 subagent
transcripts. About 610 of them belong to a session that is still on disk; the rest sit in 115 folders whose session
transcript Claude Code has already deleted. Roadmap item A2 (`docs/2026-12-tool-comparison-and-phase-4-roadmap.md` § A2,
"Suggested order" step 4) covers this, and A1 and A5 are done, so it is next.

The survey also settled where the files are and how they link, which the roadmap asked for before any parser
code:
- **Location:** every subagent transcript is `<project-dir>/<session-id>/subagents/agent-<agent-id>.jsonl`, with
  most having an `agent-<agent-id>.meta.json` beside it.
- **Links to the parent:** every entry carries the parent's `sessionId` and the agent's own `agentId`.
- **Agent teams:** teammates are subagents whose metadata has a `teamName`. They have no transcripts elsewhere.

## What Changes

1. **Subagent transcripts are indexed as children of their session.**
   - **One row per subagent** in a new `session_subagents` table. It holds the parent session id, the agent id,
     the agent that started it (for nested agents), its agent type, team, task description and truncated prompt,
     its times, active minutes, friction counts, and how it ended (finished, failed, stopped, or completion not observed).
   - **Its own facts go in the per-session tables** under a child key: tools, skills, models and tokens, files,
     events and search text.
   - **When a child is indexed:** with its parent, in every index pass, in `sessions index --session`, in the
     SessionEnd re-index, and in a rebuild from the archive, where A1 already keeps copies of the `subagents/`
     folder.
   - **Re-parse:** `PARSER_VERSION` goes from 16 to 17, so the first pass after upgrading indexes every existing
     subagent transcript.
2. **Harness agents and orphans are skipped.** Claude Code starts some agents itself, for prompt suggestions, compaction and
   side questions (162 of the 972 files, recognised by their id prefix). Those aren't indexed, so nothing lists
   or counts them. Nor are the 115 orphan folders whose session transcript is gone and was never indexed: they
   have no session to belong to.
3. **`sessions agents <session>`** prints the session's agents as a tree. Each line shows the agent type, the task,
   tool calls, active minutes, tokens, and how it ended, or "completion not observed".
4. **Search covers subagent transcripts.** (The bare word `agents` becomes the new subcommand, so
   `sessions search agents` is how to search for that word.) A hit in a subagent's text returns its parent session's card, with one
   more line naming the agent and its task. `--claude` includes subagent replies. `--mine` leaves subagent
   transcripts out, because their prompts were written by Claude, not the user.
5. **Totals exclude subagents unless asked.**
   - Every existing command prints what it prints today.
   - **`--agents`** on `cost`, `tools`, `skills`, `files` and `friction` adds each session's subagent rows to that
     session's totals. Session counts and filters still apply to the parent session.
   - Active time (`activity`, `analytics`) never includes subagent time, because it overlaps the parent's (UC3).
6. **The format canary sees subagent transcripts too.** A parse of a child records its format values like any
   other parse. Today's subagent-only values (such as the `api-request` entry types) are added to the known list,
   so the canary reports drift from now on.
7. **Refactors first.**
   - `indexer.py::_parse_session` (complexity 24) and `cli.py::format_result` (16) are both functions A2 has to
     change, and both are over the limit, so they are split first.
   - Code moves out of `search.py` (`Filters`), `indexer.py` (the project-identity helpers and `get_stats`) and
     `cli.py` (the handlers that take `--agents`), so that none of those over-limit modules grows.
   - `parsing.py::scan_transcript` is not extended. It parses a child transcript as it is, and the parent-to-child
     links come from a new pure pass.

The output of existing commands doesn't change, except search, which now finds text in subagent transcripts (item
4). Schema step 17 adds one table.

## Capabilities

### New Capabilities
- `subagent-transcripts`: which subagent transcripts are indexed and how each is linked to its parent session and
  parent agent, what a child row records, and the `sessions agents` tree.

### Modified Capabilities
- `session-indexing`: `PARSER_VERSION` 17 re-parses existing sessions once, so their children get indexed. When
  children are indexed is a `subagent-transcripts` requirement.
- `session-search`: search matches subagent text and names the agent; `--mine` leaves it out.
- `usage-signals`: `cost` and `friction` take `--agents`.
- `files-touched`: `files` takes `--agents`.
- `activity-reporting`: active time leaves subagent transcripts out.
- `format-canary`: subagent transcripts are observed too.

(`tools` and `skills` have no spec of their own. Their `--agents` flag is a requirement of `subagent-transcripts`.)

## Impact

- **Code:**
  - `session_index/subagent_shape.py` (new, pure, part of the parsing boundary): finds the parent's `Agent` calls
    and their results, and reads a child's link fields and task prompt;
  - `session_index/subagent_index.py` (new): finds a session's subagent files, skips harness agents, decides which
    need a re-parse, and writes their rows;
  - `records/subagent.py` (new), `sql/subagent.sql` (`SubagentSQL`) and
    `sql/migrations/0017_session_subagents.sql`, plus `schema.sql`;
  - `indexer.py`: `_parse_session` split so a child parse shares the read and scan, and one call per indexed
    session;
  - `search.py`: hit resolution for child keys, and the owner slot for `--agents`. `Filters` moves to its own
    module to make room;
  - `cli.py`, `cli_args.py`: `sessions agents`, `--agents` and the hit card's agent line, with `format_result`
    split first;
  - `format_known.txt`: the subagent-only values;
  - `parsing.py`: only the `PARSER_VERSION` bump.
- **Data:** the survey's numbers give about 610 child rows and their per-session rows. The first pass after
  upgrading re-parses the 537 sessions on disk and their children once.
- **Docs:** DOMAIN.md gets the subagent shapes and the new table, and the README and skill describe the new
  command and flag.
- **Not in scope:**
  - harness agents and orphan folders (item 2);
  - `--agents` on `analytics`, `activity`, `report memory` and `audit first-tool`;
  - `sessions context` and `resume` for a subagent itself;
  - the `model-calls/` and `forked-skill` files under `subagents/`;
  - a `sessions agents` listing across sessions.
