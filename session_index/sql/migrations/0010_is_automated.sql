-- Migration 10, from e4770ea (N6): automated-session flag.

ALTER TABLE sessions ADD COLUMN is_automated INTEGER DEFAULT 0;
