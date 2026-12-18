-- Migration 7, from d351cce (F7): machine hostname.

ALTER TABLE sessions ADD COLUMN machine TEXT;
