## MODIFIED Requirements

### Requirement: First-tool audit lists sessions that skipped a tool
`sessions audit first-tool --match <substring>` SHALL list the sessions where no tool name containing the substring (matched literally, ignoring ASCII case) appears among the session's first N ordinary tool calls, where N is `--within` (default 10). Results SHALL be newest first, up to `-n` (default 50).

#### Scenario: Late or missing match
- **WHEN** sessions call the matched tool third, first, never, and one makes no tool calls at all, and the audit runs with `--within 2`
- **THEN** it SHALL list the "third" and "never" sessions, and with `--within 3` only the "never" session
- Source: `tests/test_session_events.py::test_audit_lists_sessions_without_a_match_in_the_first_n_tool_calls`

#### Scenario: Underscore is literal
- **WHEN** a session's only tool is `mcp__other__bmXsearch` and the audit runs with `--match bm_search`
- **THEN** the session SHALL be listed, because `_` matches only a literal underscore
- Source: `tests/test_search_and_id_lookup.py::test_audit_match_underscore_is_literal`

#### Scenario: CLI output
- **WHEN** the user runs `sessions audit first-tool --match basic-memory --within 2` and one session qualifies
- **THEN** the CLI SHALL print `1 sessions without 'basic-memory' in their first 2 tool calls` followed by one line per session with its short ID
- Source: `tests/test_session_events.py::test_audit_cli`

#### Scenario: Nothing qualifies
- **WHEN** no session qualifies
- **THEN** the CLI SHALL print `No matching sessions lack '<match>' in their <scope>.`
- Source: (untested): `session_index/cli.py` `_cmd_audit_first_tool`

#### Scenario: Result limit
- **WHEN** more sessions qualify than `-n` allows
- **THEN** only the `-n` newest SHALL be listed
- Source: (untested): `session_index/search.py` `SessionSearch.first_tool_audit`
