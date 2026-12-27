-- Migration 2, (F0): parser version stamp.

ALTER TABLE sessions ADD COLUMN parser_version INTEGER;
