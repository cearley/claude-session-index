-- Migration 1, (v0.4.0): multi-environment support.

ALTER TABLE sessions ADD COLUMN source_env TEXT;
