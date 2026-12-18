-- Migration 2, from 73dadc4 (F0): parser version stamp.

ALTER TABLE sessions ADD COLUMN parser_version INTEGER;
