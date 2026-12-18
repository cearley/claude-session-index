-- Migration 8, from 3c39fc8 (N1): index replies and compaction summaries, not just prompts.
-- FTS5 tables can't ADD COLUMN, and session_content is a snapshot every parse
-- rebuilds (the matching PARSER_VERSION bump re-parses rows), so drop and recreate.

DROP TABLE IF EXISTS session_content;

CREATE VIRTUAL TABLE session_content USING fts5(
    session_id UNINDEXED,
    role UNINDEXED,
    content,
    tokenize='porter unicode61'
);
