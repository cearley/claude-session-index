## Why

Group C of the v1.0.0 spec gaps (`openspec/changes/archive/2026-12-18-baseline-v1-specs/proposal.md`, "Gaps noted while writing"):

- The resume command line doesn't shell-quote `cwd` (or the `CLAUDE_CONFIG_DIR` value). A path with a space or a `'` produces a command that fails or does something else. With no recorded `cwd` it prints `cd ? && ...`, which fails when pasted.
- Topic-capture state and status-line topic files are cleaned up only at a session's own `SessionEnd`, so a session that crashes or is killed leaks both forever. `SessionEnd` with no transcript also skips the state cleanup.
- `topic_capture.py` doesn't use `text.classify_user_entry`. Its "every 10 exchanges" counts raw `"type":"user"` lines (tool results included), not real turns. A slash command's raw `<command-name>` markup can become a topic.

## What Changes

- **Resume command:**
  - `cwd` and the `CLAUDE_CONFIG_DIR` value are shell-quoted (`shlex.quote`).
  - With no recorded `cwd`, the `cd ... &&` part is left out instead of printing `cd ?`.
- **Periodic capture interval:** counts real user turns (real prompts and slash commands, as classified by `text.classify_user_entry`), the same count the indexer stores as `exchange_count`. The `exchange_number` on hook topics uses that count too.
- **Topic candidates:** chosen with `text.classify_user_entry`, the same rules the indexer uses. Real prompts are candidates. A slash command contributes its arguments, when it has any, never its markup. Filler, length and fixed-phrase filters are unchanged.
- **SessionEnd:**
  - Always removes the session from the state file, even when its transcript can't be found.
  - Prunes leftovers from sessions that never reached `SessionEnd`: state entries not updated for 7 days and topic files not modified for 7 days.
- **Hardening that came out of review:**
  - A capture point saved under the old raw count is reset once it exceeds the real-turn count, so sessions already running at upgrade keep capturing.
  - Pruning errors never block SessionEnd's final topic or its re-index.
  - The state file is written atomically.
- Tests cover the UserPromptSubmit periodic capture and `resume --project .` / `--branch` from the CLI.

None of this is breaking.

## Capabilities

### Modified Capabilities

- `session-resume`:
  - Resume card prints a ready-to-run resume command (quoting, missing `cwd`).
  - `--project .` means the current folder (now tested from the CLI).
  - `--branch` filters by git branch (CLI scenario).
- `topic-capture`:
  - Topics are captured periodically during a session (real turns).
  - SessionEnd records a final topic and cleans up (state cleanup without a transcript, stale pruning).
  - Topic candidates are real recent user messages (shared classifier, slash-command arguments).

## Out of scope

- Shell-quoting the plain `→ claude --resume <id>` line on search result cards. Session IDs are UUIDs and need no quoting.
- Making the 7-day staleness window configurable.

## Impact

- Code: `session_index/cli.py` (`_resume_command`), `session_index/topic_capture.py`.
- State file entries gain an `updated_at` timestamp. Old entries without one are stamped on the next prune instead of being deleted.
- Docs: CLAUDE.md no longer says SessionEnd runs "an incremental index pass". It re-indexes only that session. This item came from the doc-drift group (E) and is fixed here because it's the same code.
