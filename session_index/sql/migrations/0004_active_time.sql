-- Migration 4, from 01199ce (F4): active time, not just wall-clock span.

ALTER TABLE sessions ADD COLUMN active_minutes INTEGER;
ALTER TABLE sessions ADD COLUMN active_days INTEGER;
