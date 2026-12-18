## 1. Spec
- [x] 1.1 Deltas; `openspec validate fix-resume-and-topic-capture --strict`

## 2. Resume command
- [x] 2.1 Test: cwd and CLAUDE_CONFIG_DIR with spaces/quotes are shell-quoted
- [x] 2.2 Test: no cwd → no `cd` part
- [x] 2.3 Test: `resume --project .` and `--branch` from the CLI
- [x] 2.4 Implement

## 3. Periodic capture counts real turns
- [x] 3.1 Test: below 10 real turns → no capture, even with many tool-result entries
- [x] 3.2 Test: at 10 real turns → topic file, hook_periodic row, state capture point
- [x] 3.3 Test: no second capture until 10 more real turns
- [x] 3.4 Implement with text.classify_user_entry

## 4. Candidates via the shared classifier
- [x] 4.1 Test: a slash command with arguments yields its arguments; markup never appears in a topic
- [x] 4.2 Implement; existing candidate tests stay green

## 5. SessionEnd cleanup
- [x] 5.1 Test: state entry removed even without a transcript
- [x] 5.2 Test: stale (>7 days) state entries and topic files pruned; fresh ones kept; entries without updated_at stamped, not dropped
- [x] 5.3 Implement

## 6. Wrap-up
- [x] 6.1 `uv run pytest` green; `just lint` on touched files (no new findings)
