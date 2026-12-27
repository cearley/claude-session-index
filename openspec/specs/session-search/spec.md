# session-search Specification

## Purpose

Defines full-text search over sessions: what is searched (prompts, Claude's replies, compaction summaries), how queries are interpreted, result shape, and how to read a session's conversation with `context`.

## Requirements

### Requirement: Bare text runs a search
The system SHALL treat a `sessions` invocation whose first argument is neither a known subcommand nor a flag as a full-text search, joining every argument before the first flag into one query and passing the remaining arguments to `search` as its flags.

#### Scenario: Multi-word bare query
- **WHEN** the user runs `sessions auth module`
- **THEN** the system SHALL run the same search as `sessions search "auth module"` and print `🔍 1 results for "auth module"` followed by the matching sessions
- Source: `tests/test_cli_characterization.py::test_bare_text_defaults_to_search`

#### Scenario: Flags after bare text
- **WHEN** the user runs `sessions webhook debugging -n 5 --claude`
- **THEN** the system SHALL search for `webhook debugging` with `-n 5 --claude` applied, treating every argument from the first one starting with `-` onward as a flag or flag value
- Source: (untested) `session_index/cli.py` `main` (bare-text rewrite)

#### Scenario: No arguments
- **WHEN** the user runs `sessions` with no arguments
- **THEN** the system SHALL print the help text and exit 0
- Source: (untested) `session_index/cli.py` `main`

### Requirement: Search covers prompts, Claude's replies and compaction summaries
The system SHALL match a search query against the user's prompts, Claude's reply text and compaction-summary text, and SHALL return at most one result per session, reporting which of the three the best-ranked match came from. What each role contains is defined in `docs/DOMAIN.md` (SessionContent). Only the first 50 prompts longer than 10 characters are indexed, up to a character cap.

#### Scenario: Match only in Claude's reply
- **WHEN** a phrase appears only in Claude's reply in a session and the user searches for it with no flags
- **THEN** the system SHALL return that session once, with the match reported as coming from Claude's reply (`assistant`)
- Source: `tests/test_assistant_text_search.py::test_search_with_no_flags_finds_a_match_in_assistant_text`

#### Scenario: Match in the user's prompt
- **WHEN** the user runs `sessions search "auth module"` and that phrase is in their own prompt
- **THEN** the system SHALL print the session with the matching prompt text as a quoted snippet
- Source: `tests/test_cli_characterization.py::test_search_bare_query`

#### Scenario: Tool-call input is not searchable reply text
- **WHEN** Claude's turn contains a `tool_use` block (e.g. a Bash `grep -r webhook` command) alongside reply text
- **THEN** the system SHALL index the reply text but not the tool call's input
- Source: `tests/test_assistant_text_search.py::test_assistant_text_is_extracted_excluding_tool_use_blocks`

#### Scenario: Streamed duplicate replies are indexed once
- **WHEN** the transcript repeats an assistant message chunk with the same message id
- **THEN** the system SHALL index that reply text only once
- Source: `tests/test_assistant_text_search.py::test_duplicate_streamed_assistant_chunks_are_not_indexed_twice`

#### Scenario: Snippet tagged with where it matched
- **WHEN** a result's best match is in Claude's reply or a compaction summary
- **THEN** the system SHALL print the snippet followed by ` (assistant)` or ` (summary)`; a match in the user's own text SHALL carry no tag
- Source: (untested) `session_index/cli.py` `_format_snippet_line`

### Requirement: --mine and --claude narrow the search
The system SHALL restrict matching to the user's own prompts when `--mine` is given and to Claude's replies when `--claude` is given. Compaction summaries SHALL only be searched when neither restriction applies.

#### Scenario: --mine excludes Claude-only matches
- **WHEN** a phrase appears only in Claude's reply and the user searches with `--mine`
- **THEN** the system SHALL return no results, and the same search with `--claude` SHALL return the session
- Source: `tests/test_assistant_text_search.py::test_mine_flag_limits_to_user_text`

#### Scenario: --claude excludes user-only matches
- **WHEN** a phrase appears only in the user's prompt and the user searches with `--claude`
- **THEN** the system SHALL return no results, and the same search with `--mine` SHALL return the session
- Source: `tests/test_assistant_text_search.py::test_claude_flag_excludes_user_only_matches`

#### Scenario: Both flags given
- **WHEN** the user passes both `--mine` and `--claude`
- **THEN** the system SHALL search all roles, the same as passing neither
- Source: (untested) `session_index/search.py` `SessionSearch.search`

### Requirement: Search result count and output
The system SHALL return at most `-n`/`--limit` sessions (default 20), best-ranked first, each printed as a result card ending with a `→ claude --resume <session_id>` line, and SHALL print `No results for: <query>` when nothing matches. A query that is empty or only whitespace SHALL be rejected before searching.

#### Scenario: No matches
- **WHEN** the user runs `sessions search zzznomatch` and no session contains it
- **THEN** the system SHALL print exactly `No results for: zzznomatch`
- Source: `tests/test_cli_characterization.py::test_search_no_results`

#### Scenario: Empty query
- **WHEN** the user runs `sessions search ""` or `sessions search "   "`
- **THEN** the system SHALL print `Search query is empty.` to stderr and exit with status 2, without an FTS5 error
- Source: `tests/test_search_and_id_lookup.py::test_search_empty_query_is_a_usage_error`

#### Scenario: Empty query through the API
- **WHEN** `SessionSearch.search` is called with an empty or whitespace-only query
- **THEN** it SHALL return no results instead of raising
- Source: `tests/test_search_and_id_lookup.py::test_search_method_returns_nothing_for_blank_query`

#### Scenario: Result card
- **WHEN** a search matches a session
- **THEN** its card SHALL show the 8-character session ID prefix, the title, a metadata line, the snippet, and `→ claude --resume <full session_id>`
- Source: `tests/test_cli_characterization.py::test_search_bare_query`

#### Scenario: Limit
- **WHEN** the user runs `sessions search webhook -n 5` and more than five sessions match
- **THEN** the system SHALL print only the five best-ranked sessions
- Source: (untested) `session_index/search.py` `SessionSearch.search`

### Requirement: Query text is matched literally
The system SHALL treat each whitespace-separated word of the query as a literal term, so that periods, hyphens and the words AND, OR, NOT and NEAR do not act as search operators, and SHALL keep a double-quoted phrase together as one phrase. A session matches only when one of its roles (prompts, replies or compaction summaries) contains every term; terms split across roles don't match.

#### Scenario: Terms split across roles
- **WHEN** one term appears only in a session's prompts and another only in Claude's replies, and the user searches for both
- **THEN** that session SHALL NOT match
- Source: (untested) `session_index/indexer.py:717-727`, `session_index/search.py:137-143`; confirmed at runtime during review

#### Scenario: Reserved word in the query
- **WHEN** the user searches for `NOT working`
- **THEN** the system SHALL look for sessions containing both the word "NOT" and the word "working", without a syntax error
- Source: (untested) `session_index/search.py` `_escape_fts_query`

#### Scenario: Punctuated token
- **WHEN** the user searches for `config.py` or `rate-limit`
- **THEN** the system SHALL quote the token so it isn't parsed as an operator; the tokenizer still splits it into the adjacent words `config` `py` (matched as a phrase, with stemming)
- Source: (untested) `session_index/search.py` `_escape_fts_query`

#### Scenario: Quoted phrases
- **WHEN** the user searches for `"payload change" "schema change"`
- **THEN** the system SHALL match sessions where both phrases appear in the same role's text
- Source: `tests/test_assistant_text_search.py::test_search_with_no_flags_finds_a_match_in_assistant_text`

#### Scenario: Unterminated quote
- **WHEN** the query contains an opening `"` with no closing quote
- **THEN** the system SHALL treat the rest of the query after that quote as one phrase
- Source: (untested) `session_index/search.py` `_escape_fts_query`

### Requirement: --context shows conversation excerpts per result
The system SHALL, when `search` is given `--context`, print under each result card up to three exchanges from that session that match the query, each with its timestamp and the first 250 characters of the user's message and Claude's reply.

#### Scenario: Search with --context
- **WHEN** the user runs `sessions search auth --context`
- **THEN** each result SHALL be followed by boxed exchanges headed by a timestamp like `┌─ Feb 01, 09:00`, showing `🧑` user text and `🤖` reply text
- Source: `tests/test_cli_characterization.py::test_search_with_context_flag`

### Requirement: The context command shows a session's exchanges
The system SHALL, for `sessions context <session_id> [query]`, read the session's transcript and print a header card (title, date, project, exchange count, duration, resume command) followed by up to `-n` (default 10) user/assistant exchanges. When a query is given, it SHALL keep only exchanges whose user or assistant text matches the query as a case-insensitive regular expression, falling back to a plain substring and then to any query word longer than two characters.

#### Scenario: All exchanges
- **WHEN** the user runs `sessions context compaction-session`
- **THEN** the system SHALL print the header card with `→ claude --resume compaction-session`, the line `All exchanges (N shown):`, and each exchange's user and reply text
- Source: `tests/test_cli_characterization.py::test_context`

#### Scenario: Filter by query
- **WHEN** the user runs `sessions context a5b111c6 "failure"`
- **THEN** the system SHALL print `Matching exchanges for "failure":` followed only by exchanges containing a match
- Source: (untested) `session_index/analyzer.py` `extract_exchanges`

#### Scenario: Unknown session
- **WHEN** no session matches the given ID
- **THEN** the system SHALL print `Session not found: <id>`
- Source: (untested) `session_index/analyzer.py` `get_context`

### Requirement: Session IDs can be given as a prefix
The system SHALL accept an ID shorter than a full 36-character session ID as a prefix for `context`, `topics`, `files --session` and `index --session`, resolving it to the one session whose ID starts with it, with `%` and `_` matched literally. An ID of 36 or more characters SHALL be used as given. An ID that is itself a session ID SHALL resolve to that session; otherwise a prefix matching more than one session SHALL be an error, not an arbitrary pick.

#### Scenario: Short prefix resolves
- **WHEN** the user passes `compacti` and a session `compaction-session` exists
- **THEN** the system SHALL resolve it to `compaction-session`
- Source: `tests/test_session_lookup.py::test_resolve_session_prefix_matches_a_short_prefix`, `tests/test_cli_characterization.py::test_topics_by_prefix`

#### Scenario: Prefix with no match
- **WHEN** the user runs `sessions topics zzznotasession`
- **THEN** the system SHALL print `No session found matching: zzznotasession`
- Source: `tests/test_session_lookup.py::test_resolve_session_prefix_returns_none_when_no_match`, `tests/test_cli_characterization.py::test_topics_no_match`

#### Scenario: Ambiguous prefix
- **WHEN** the user runs `sessions topics c` or `sessions context c` and sessions `compaction-session` and `custom-title-session` both exist
- **THEN** the system SHALL print `Ambiguous session ID 'c' matches 2 sessions: compaction-session, custom-title-session` to stderr and exit with status 1, listing at most five IDs followed by `, ...` when there are more
- Source: `tests/test_search_and_id_lookup.py::test_resolve_session_prefix_raises_on_ambiguity`, `tests/test_search_and_id_lookup.py::test_topics_ambiguous_prefix_lists_candidates`, `tests/test_search_and_id_lookup.py::test_context_ambiguous_prefix_lists_candidates`

#### Scenario: Exact ID wins over longer IDs it prefixes
- **WHEN** sessions `basic-session` and `basic-session-2` exist and the user passes `basic-session`
- **THEN** the system SHALL resolve it to `basic-session`, while `basic-se` SHALL be ambiguous
- Source: `tests/test_search_and_id_lookup.py::test_exact_id_wins_over_a_longer_id_it_prefixes`

#### Scenario: Wildcard characters are literal
- **WHEN** the user passes `%` or `_` as (part of) a prefix
- **THEN** the system SHALL match only session IDs containing that literal character at that position
- Source: `tests/test_search_and_id_lookup.py::test_prefix_wildcards_are_literal`

#### Scenario: Full-length ID passes through
- **WHEN** the given ID is 36 characters or longer
- **THEN** the system SHALL use it unchanged, without first checking that it exists
- Source: `tests/test_session_lookup.py::test_resolve_session_prefix_passes_through_full_length_ids_unchecked`

#### Scenario: Prefix for context
- **WHEN** the user runs `sessions context compacti`
- **THEN** the system SHALL show the session whose ID starts with `compacti`
- Source: `tests/test_search_and_id_lookup.py::test_context_accepts_a_prefix`

### Requirement: Search covers subagent transcripts
A search SHALL also match the text of indexed subagent transcripts (subagent-transcripts). A match in a child SHALL count as a match in its session: the session SHALL appear once, ranked by its best match across itself and its children. When that best match is in a child, its result card SHALL carry one more line naming the agent type, agent id and task.

#### Scenario: Subagent-only term found
- **WHEN** a term appears only in a child's reply
- **THEN** searching it SHALL return the parent session's card, with a line naming the child's type, id and task
- Source: `tests/test_search_subagents.py::test_child_only_term_found` (written in this change)

#### Scenario: One card per session
- **WHEN** a term appears in a session and in two of its children
- **THEN** the session SHALL be returned once
- Source: `tests/test_search_subagents.py::test_one_card_per_session` (written in this change)

#### Scenario: Many children don't crowd out other sessions
- **WHEN** one session's 60 children all match a term that 20 other sessions also match, and the limit is 20
- **THEN** the results SHALL hold 20 distinct sessions
- **AND** a search with `--include-automated` SHALL also return 20 distinct sessions
- Source: `tests/test_search_subagents.py::test_children_dont_crowd_out_sessions` (written in this change)
- Source: `tests/test_search_subagents.py::test_one_card_per_session` (written in this change)

### Requirement: Role filters and context for subagent hits
`--claude` SHALL match children's replies. `--mine` SHALL NOT match children at all, because a child's prompts are written by Claude, not the user. `--context` under a hit whose best match is in a child SHALL show exchanges from that child's transcript.

#### Scenario: --mine leaves children out
- **WHEN** a term appears only in a child's prompt
- **THEN** a plain search SHALL find it and `--mine` SHALL NOT
- Source: `tests/test_search_subagents.py::test_mine_excludes_children` (written in this change)

#### Scenario: Context from the child
- **WHEN** `--context` is given and a session's best match is in a child
- **THEN** the exchanges shown SHALL come from the child's transcript
- Source: `tests/test_search_subagents.py::test_context_reads_child_transcript` (written in this change)
