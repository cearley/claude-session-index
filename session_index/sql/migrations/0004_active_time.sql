-- Migration 4, (F4): active time, not just wall-clock span.

ALTER TABLE sessions ADD COLUMN active_minutes INTEGER;
ALTER TABLE sessions ADD COLUMN active_days INTEGER;
