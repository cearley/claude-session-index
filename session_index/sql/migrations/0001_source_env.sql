-- Migration 1, from 2fdf5b4 (v0.4.0): multi-environment support.

ALTER TABLE sessions ADD COLUMN source_env TEXT;
