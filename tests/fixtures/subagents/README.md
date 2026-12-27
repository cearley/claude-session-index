# Subagent fixtures (A2 task 1.2)

One projects dir, one session (`5ab0c0de-…-0000000000a2`), built from real Claude Code shapes with made-up
content. Under `<session>/subagents/`:

| File | Covers |
|---|---|
| `agent-a1f0001` + meta | metadata child (`Explore`); parent result `async_launched`, meta `finished`; three Reads; starts `a3f0003` |
| `agent-a2f0002` | no metadata, linked through `toolUseResult.agentId` (`completed`) |
| `agent-a3f0003` + meta | nested child (`parentAgentId` `a1f0001`) |
| `agent-a4f0004` + `.forked-skill.json`, `.forked-skill.marker.json` | forked skill linked through a `Skill` call (`review`) |
| `agent-a5f0005` + meta | first entry is an `attachment`; 1,000-character prompt |
| `agent-a6f0006` + meta | `stoppedByUser` |
| `agent-aux-writer-7f0007ab` + meta | team child (`teamName` `ux`), named id, `teammate_spawned`, prompt in a `<teammate-message>` tag |
| `agent-a8f0008` + meta | failed: `is_error` result with no `agentId`, linked through `meta.toolUseId` |
| `agent-a9f0009` | unlinked: no metadata, no parent call |
| `agent-aprompt_suggestion-ff01`, `agent-acompact-ff02`, `agent-aside_question-ff03` | harness agents |
| `model-calls/calls.jsonl.record` | a non-agent file |

`0dd0c0de-…-0000000000f1/subagents/` is an orphan folder: no `0dd0c0de-….jsonl` beside it.
