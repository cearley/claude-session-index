## 1. Tests first
- [x] 1.1 tests/test_env_matching.py: exact names (claude/work/work2), current matches one dir, path with or without /projects, analytics CLI and API, unknown name error, current with no sessions is empty; watched 9 fail
## 2. Implementation
- [x] 2.1 search.py: env_name, env_matches, env_names, env_condition; find uses env_condition
- [x] 2.2 analyzer.py: _analytics_filters uses env_condition
- [x] 2.3 cli.py: _env_label reuses env_name; _resolve_env rejects unknown names; --env help text
## 3. Docs
- [x] 3.1 README, CLAUDE.md, SKILL.md describe exact matching; drop the /.claude/ workaround
