-- Migration 10, (N6): automated-session flag.

ALTER TABLE sessions ADD COLUMN is_automated INTEGER DEFAULT 0;
