# Spec Delta

## Purpose
Record what a session's hooks and permission checks did: every hook run with its outcome, every tool call or turn end a hook blocked or a permission check denied, with its source, and what the user did next. `sessions hooks` summarizes this per hook across sessions.

## ADDED Requirements

### Requirement: Hook runs from attachments
On each parse the system SHALL record one hook run for each hook `attachment` entry, numbered 0, 1, … in transcript order, with its time, hook event (`hookEvent`), hook name (`hookName`), the tool call or prompt it belongs to (`toolUseID`), and its command, exit code and duration when the entry has them. Its outcome SHALL follow the attachment type:

| Attachment type | Outcome |
|---|---|
| `hook_success`, `async_hook_response` | `ran` |
| `hook_additional_context` | `context` |
| `hook_system_message` | `message` |
| `hook_blocking_error` | `blocked` |
| `hook_non_blocking_error` | `error` |
| `hook_cancelled` | `cancelled` |
| `hook_stopped_continuation` | `stopped` |

A `hook_blocking_error`'s `blockingError` is an object; its `blockingError` field SHALL be the run's message and its `command` field the run's command. Other attachment types, including `command_permissions`, SHALL NOT be hook runs. Subagent transcripts SHALL have their runs recorded under their child key.

#### Scenario: A successful PreToolUse hook
- **WHEN** a transcript has a `hook_success` attachment with hook event `PreToolUse`, hook name `PreToolUse:Bash`, command `check.sh`, exit code 0 and duration 12
- **THEN** one run SHALL be recorded with outcome `ran`, hook name `PreToolUse:Bash`, command `check.sh`, exit code 0 and duration 12
- Source: `tests/test_hook_shape.py::test_hook_success_is_a_run` (written in this change)

#### Scenario: Context and an error from the same call
- **WHEN** a tool call has a `hook_success`, a `hook_additional_context` and a `hook_non_blocking_error` attachment, each with hook name `PostToolUse:Edit`
- **THEN** three runs SHALL be recorded, with outcomes `ran`, `context` and `error`, in that order
- Source: `tests/test_hook_shape.py::test_each_attachment_is_a_run` (written in this change)

#### Scenario: Blocking error names its command
- **WHEN** a `hook_blocking_error` attachment's `blockingError` is `{"blockingError": "Run the tests first", "command": "gate.sh"}`
- **THEN** its run SHALL have outcome `blocked`, message `Run the tests first` and command `gate.sh`
- Source: `tests/test_hook_shape.py::test_blocking_error_object` (written in this change)

#### Scenario: Not a hook
- **WHEN** a transcript has a `command_permissions` attachment
- **THEN** no run SHALL be recorded for it
- Source: `tests/test_hook_shape.py::test_command_permissions_not_a_run` (written in this change)

### Requirement: Hook runs from Stop summaries
A `stop_hook_summary` system entry SHALL add runs, with hook event and hook name `Stop` (`SubagentStop` in a subagent transcript), for what the attachments sharing its `toolUseID` don't already record:
- a `ran` run, with that item's command and duration, for each `hookInfos` item whose command no `ran`, `error`, `cancelled` or `blocked` attachment run of that `toolUseID` has (a `blocked` run's command being its `blockingError.command`), and no `blocked` run this summary adds has;
- an `error` run, with no command and the item as message, for each `hookErrors` item whose index is in `failedHookErrorIndexes` (a missing field counting as empty) and whose text no `hook_non_blocking_error` attachment of that `toolUseID` has as its message;
- a `blocked` run, with the item as message and the command in brackets at its start, `[<command>]: `, when it has one, for each other `hookErrors` item whose text no `hook_blocking_error` attachment of that `toolUseID` has as its message;
- a `stopped` run when `preventedContinuation` is true, unless a `hook_stopped_continuation` attachment shares the `toolUseID`.

#### Scenario: Summary without attachments
- **WHEN** a `stop_hook_summary` lists two hooks, has no `hookErrors`, and no attachment shares its `toolUseID`
- **THEN** two `ran` runs with hook name `Stop` SHALL be recorded, with the listed commands
- Source: `tests/test_hook_shape.py::test_stop_summary_without_attachments` (written in this change)

#### Scenario: Summary lists hooks the attachments don't
- **WHEN** a `stop_hook_summary` lists commands `a.sh`, `b.sh`, `gate.sh` and `tests.sh`, two `hook_success` attachments of its `toolUseID` have commands `a.sh` and `b.sh`, and a `hook_blocking_error` attachment has command `tests.sh`
- **THEN** one more run SHALL be recorded, `ran` with command `gate.sh`, for four in all
- Source: `tests/test_hook_shape.py::test_stop_summary_adds_missing_commands` (written in this change)

#### Scenario: A failed Stop hook
- **WHEN** a `stop_hook_summary` has `hookErrors` `["exit 1: no such file"]` and `failedHookErrorIndexes` `[0]`
- **THEN** an `error` run with message `exit 1: no such file` SHALL be recorded
- Source: `tests/test_hook_shape.py::test_stop_summary_failed_error` (written in this change)

#### Scenario: A failed Stop hook with its attachment
- **WHEN** a `stop_hook_summary` has `hookErrors` `["exit 1: no such file"]` and `failedHookErrorIndexes` `[0]`, and a `hook_non_blocking_error` attachment of its `toolUseID` has `stderr` `exit 1: no such file`
- **THEN** only the attachment's `error` run SHALL be recorded for that failure
- Source: `tests/test_hook_shape.py::test_stop_summary_failed_error_with_attachment` (written in this change)

#### Scenario: A summary block that names its script
- **WHEN** a `stop_hook_summary` lists command `gate.sh`, has `hookErrors` `["[gate.sh]: UNIT TESTS FAILED"]` and `failedHookErrorIndexes` `[]`, and no attachment shares its `toolUseID`
- **THEN** one `blocked` run with command `gate.sh` SHALL be recorded, and no `ran` run for `gate.sh`
- Source: `tests/test_hook_shape.py::test_stop_summary_block_names_its_command` (written in this change)

#### Scenario: Two block reasons, one attachment
- **WHEN** a `stop_hook_summary` has `hookErrors` `["Run the tests first", "Update the docs"]`, `failedHookErrorIndexes` `[]`, and one `hook_blocking_error` attachment of its `toolUseID` with message `Run the tests first`
- **THEN** one `blocked` run with message `Update the docs` SHALL be added, for two `blocked` runs in all
- Source: `tests/test_hook_shape.py::test_stop_summary_block_reasons_per_item` (written in this change)

#### Scenario: A Stop block in the summary only
- **WHEN** a `stop_hook_summary` has `hookErrors` `["Run the tests first"]`, `failedHookErrorIndexes` `[]`, `preventedContinuation` true, and no blocking or stopped attachment shares its `toolUseID`
- **THEN** a `blocked` run with message `Run the tests first` and a `stopped` run SHALL be recorded
- Source: `tests/test_hook_shape.py::test_stop_summary_block` (written in this change)

### Requirement: Blocked and denied calls are guardrail hits
On each parse the system SHALL record a guardrail hit for each hook block and each denial, numbered 0, 1, … in transcript order, with the number of its event in the event log when it is a tool result (a Stop block has no event):
- a failed tool result (`is_error: true`) is a **hook block** when its `tool_use_id` matches an earlier `hook_blocking_error` attachment's `toolUseID` (hook name from the attachment), or its text starts `<HookEvent>:<Tool> hook error: ` (hook name from the text), or its entry's `permissionDecision` is a `reject` whose `source` or `reasonType` is `hook` (hook name from the text when it has one, otherwise the `reasonCode`);
- a `blocked` run whose hook event is `Stop` or `SubagentStop` is a **hook block** with no tool;
- any other failed tool result is a **denial** when its entry's `permissionDecision` is a `reject`, or, when the entry has no `permissionDecision`, it has a `toolDenialKind`, or, when it has neither, its text starts with one of the denial phrases in `docs/DOMAIN.md`; except that a user's reply to `AskUserQuestion` or `ExitPlanMode` (source `user_reject`, kind `user-rejected` with no decision, or the user phrase in older text) SHALL NOT be a hit, nor SHALL a `user_reject` whose call the transcript doesn't hold.

A hook block SHALL also record the command of the hook that blocked, when the transcript names it: the attachment's command, or the text in brackets directly after `hook error: ` when it is followed by `: `, or the `blocked` run's command for a Stop block. A block whose text has no such brackets SHALL have no command.

Every hit SHALL record the tool it stopped (none for a Stop block) and its message, up to 500 characters: the result text, or the run's message for a Stop block. A failed result that is neither SHALL NOT be a hit.

#### Scenario: PreToolUse block by text
- **WHEN** a `Bash` call's result is an error whose text is `PreToolUse:Bash hook error: Use bm_write instead`, and its entry's `permissionDecision` has source `hook`
- **THEN** one hook block SHALL be recorded with hook name `PreToolUse:Bash`, tool `Bash` and that text as message
- Source: `tests/test_hook_shape.py::test_pretooluse_block_by_text` (written in this change)

#### Scenario: PreToolUse block that names its script
- **WHEN** a `Bash` call's result is an error whose text is `PreToolUse:Bash hook error: [bash "guard.sh"]: Do not edit JSON config`
- **THEN** one hook block SHALL be recorded with hook name `PreToolUse:Bash` and command `bash "guard.sh"`
- Source: `tests/test_hook_shape.py::test_text_block_names_its_command` (written in this change)

#### Scenario: A bracketed message is not a command
- **WHEN** a `Read` call's result is an error whose text is `PreToolUse:Read hook error: [OMC READ BUDGET] Denied: big.md is too large`
- **THEN** the hook block SHALL have no command
- Source: `tests/test_hook_shape.py::test_bracketed_message_is_not_a_command` (written in this change)

#### Scenario: PreToolUse block by attachment
- **WHEN** a `hook_blocking_error` attachment with hook name `PreToolUse:Read` and `toolUseID` `t1` is followed by a failed result for `t1` whose text is the bare blocking message
- **THEN** one hook block SHALL be recorded, named `PreToolUse:Read`, with tool `Read`, and no other hit for that call
- Source: `tests/test_hook_shape.py::test_pretooluse_block_by_attachment` (written in this change)

#### Scenario: Plugin permission hook
- **WHEN** a failed result's `permissionDecision` is a `reject` with source `config`, reason type `hook` and reason code `hook:tool.check`, and its text has no hook-error prefix
- **THEN** one hook block SHALL be recorded with hook name `hook:tool.check`
- Source: `tests/test_hook_shape.py::test_permission_hook_block` (written in this change)

#### Scenario: Stop block
- **WHEN** a Stop hook's `hook_blocking_error` attachment has message `Run the tests first`
- **THEN** one hook block SHALL be recorded with hook name `Stop`, no tool and that message
- Source: `tests/test_hook_shape.py::test_stop_block` (written in this change)

#### Scenario: Older transcript, text only
- **WHEN** a failed `Edit` result's entry has no `permissionDecision` and its text starts `The user doesn't want to proceed with this tool use`
- **THEN** one denial SHALL be recorded with source `user`
- Source: `tests/test_hook_shape.py::test_denial_from_text` (written in this change)

#### Scenario: A question answered is not a denial
- **WHEN** an `AskUserQuestion` result is an error with `permissionDecision` source `user_reject`, and so is an `ExitPlanMode` result
- **THEN** no hit SHALL be recorded for either
- Source: `tests/test_hook_shape.py::test_question_reply_not_a_denial` (written in this change)

#### Scenario: An ordinary failure
- **WHEN** a `Bash` result is an error whose text is `Exit code 1` and whose entry has no `permissionDecision`
- **THEN** no hit SHALL be recorded
- Source: `tests/test_hook_shape.py::test_ordinary_failure_not_a_hit` (written in this change)

#### Scenario: One user entry, two results
- **WHEN** one user entry holds a failed result with `Exit code 1` and a failed result with a hook-error prefix
- **THEN** exactly one hit SHALL be recorded, and its event number SHALL be that of the result's `hook_block` event
- Source: `tests/test_hook_shape.py::test_mixed_entry_pairs_hits_with_events` (written in this change)

#### Scenario: A result beside a text block
- **WHEN** a user entry holds a text block and a failed result with a hook-error prefix
- **THEN** no hit SHALL be recorded, because the event log has no event for a result in such an entry
- Source: `tests/test_hook_shape.py::test_result_beside_text_is_not_a_hit` (written in this change)

### Requirement: Denial sources
A denial's source SHALL come from its `permissionDecision`, by the first rule that matches: `user` (source `user_reject`); then, where a name matches the reason type or the reason code up to its first colon, `classifier` (`classifier`); `rule` (`rule`); `unapproved` (`bashMiss` or `subcommands`, a command that needed approval no one gave); `safety` (`safetyCheck`); `mode` (`mode`); otherwise `other`. Without a `permissionDecision`, the source SHALL come from `toolDenialKind`: `user` for `user-rejected`, `classifier` for a kind starting `automode-`, otherwise `other`. A text-only denial SHALL take the source its phrase gives in `docs/DOMAIN.md`.

#### Scenario: Sources
- **WHEN** failed results carry `reject` decisions with source `user_reject` on `Edit`; reason type `classifier`; reason code `rule:localSettings` with reason type `subcommandResults`; reason code `bashMiss:too-complex`; reason type `safetyCheck`; and reason code `unknown` with reason type `asyncAgent`
- **THEN** six denials SHALL be recorded with sources `user`, `classifier`, `rule`, `unapproved`, `safety` and `other`
- Source: `tests/test_hook_shape.py::test_denial_sources` (written in this change)

#### Scenario: A denial kind without a decision
- **WHEN** an `Edit` result's entry has `toolDenialKind` `user-rejected` and no `permissionDecision`, and a `Write` result's entry has `toolDenialKind` `permission-rule`, no `permissionDecision` and a text that matches no phrase
- **THEN** two denials SHALL be recorded, with sources `user` and `other`
- Source: `tests/test_hook_shape.py::test_denial_kind_without_decision` (written in this change)

### Requirement: What came after a hit
Each guardrail hit SHALL record what came next: `interrupt` when the next user-side entry (a real prompt, slash command or interrupt marker) is an interrupt marker, `correction` when it is a prompt containing one of the configured `correction_patterns`, otherwise nothing. Only entries before the next tool, agent or skill call of a later assistant message SHALL count (parallel calls of the blocked call's own message can be logged after its result), and entries Claude Code writes itself (`isMeta`, such as a Stop hook's feedback) SHALL be passed over. For a denial with source `user`, the text after `the user said:` in the result SHALL be checked for a correction first, and an interrupt marker ending `for tool use]` directly after it SHALL be read as part of the rejection and skipped.

#### Scenario: Block then interrupt
- **WHEN** a hook block is followed by an interrupt marker before any further tool call
- **THEN** the hit SHALL record `interrupt`
- Source: `tests/test_hook_shape.py::test_block_then_interrupt` (written in this change)

#### Scenario: Block then correction
- **WHEN** a hook block is followed by the prompt `no, that's wrong, use the other path` with the default correction patterns
- **THEN** the hit SHALL record `correction`
- Source: `tests/test_hook_shape.py::test_block_then_correction` (written in this change)

#### Scenario: Agent moved on
- **WHEN** a hook block is followed by another tool call and only then an interrupt
- **THEN** the hit SHALL record nothing
- Source: `tests/test_hook_shape.py::test_block_then_tool_call` (written in this change)

#### Scenario: Hook feedback is not the user
- **WHEN** a Stop hook's block is followed by a meta entry starting `Stop hook feedback:` and then an interrupt marker
- **THEN** the hit SHALL record `interrupt`
- Source: `tests/test_hook_shape.py::test_hook_feedback_is_passed_over` (written in this change)

#### Scenario: The user's own rejection
- **WHEN** a user denial of `Edit` whose result text ends `the user said:\nthat's wrong, keep the old name` is followed by `[Request interrupted by user for tool use]`
- **THEN** the hit SHALL record `correction`
- Source: `tests/test_hook_shape.py::test_user_rejection_reply_is_a_correction` (written in this change)

### Requirement: Hooks report
`sessions hooks` SHALL list one line per hook name, with: runs (rows with outcome `ran`, `error` or `cancelled`), context added (rows with outcome `context`), messages, blocks (guardrail hits of that name), errors, cancellations, stops, blocks followed by an interrupt or correction, and the number of sessions. A hook name with hits but no runs (such as `hook:tool.check`) SHALL be listed with 0 runs. Lines SHALL be sorted by blocks plus errors, then runs, most first. `--days N`, `--week` and `--month` SHALL keep sessions last active in the period, as `sessions cost` does. `--agents` SHALL add subagent runs and hits. Automated sessions SHALL be left out unless `--include-automated` is given.

`--name X` SHALL keep hook names equal to `X`, or that start with `X:`, and SHALL then also list the 20 newest sessions (`--top N` for another number) with their runs, blocks and errors, newest first, saying how many more there are, each command whose runs had outcome `error` or `cancelled`, with its count and the first line of its last message, and each command that blocked, with its count, blocks with no recorded command being counted together as `script not recorded`. `--top` without `--name` SHALL be an error with exit status 2. The command SHALL open the database read-only and SHALL NOT migrate it; a database without the hook tables SHALL read as having no hook runs.

#### Scenario: Summary line
- **WHEN** two sessions have 10 `PreToolUse:Bash` runs between them, 2 hook blocks named `PreToolUse:Bash`, one of them followed by an interrupt, and 1 error
- **THEN** `sessions hooks` SHALL print a `PreToolUse:Bash` line with 10 runs, 2 blocks, 1 error, 1 followed by an interrupt or correction, and 2 sessions
- Source: `tests/test_hooks_cli.py::test_summary_line` (written in this change)

#### Scenario: By hook event
- **WHEN** `sessions hooks --name PreToolUse` runs over runs named `PreToolUse:Bash`, `PreToolUse:Read` and `Stop`
- **THEN** it SHALL list `PreToolUse:Bash` and `PreToolUse:Read` only, with their sessions
- Source: `tests/test_hooks_cli.py::test_name_matches_event` (written in this change)

#### Scenario: More sessions than are listed
- **WHEN** `sessions hooks --name Stop --top 1` runs over runs in 3 sessions
- **THEN** it SHALL list the newest session and say that 2 more are not listed, and the summary line SHALL count 3 sessions
- Source: `tests/test_hooks_cli.py::test_top_limits_the_sessions` (written in this change)

#### Scenario: Failing commands
- **WHEN** `sessions hooks --name PostToolUse:Edit` runs and one command had three `error` runs, the last with message `No such file\nmore`
- **THEN** the command SHALL be listed with count 3 and `No such file`
- Source: `tests/test_hooks_cli.py::test_failing_commands` (written in this change)

#### Scenario: Blocking commands
- **WHEN** `sessions hooks --name PreToolUse:Bash` runs over two blocks by `guard.sh` and one block with no command
- **THEN** it SHALL list `guard.sh` with 2 blocks and `script not recorded` with 1
- Source: `tests/test_hooks_cli.py::test_blocking_commands` (written in this change)

#### Scenario: Database from before this change
- **WHEN** `sessions hooks` runs on a database without the hook tables
- **THEN** it SHALL print that no hook runs are recorded, and the database's schema version SHALL be unchanged
- Source: `tests/test_hooks_cli.py::test_old_db_reads_as_empty` (written in this change)
