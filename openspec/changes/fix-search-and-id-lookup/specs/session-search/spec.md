## MODIFIED Requirements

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
