-- Migration 7, (F7): machine hostname.

ALTER TABLE sessions ADD COLUMN machine TEXT;
