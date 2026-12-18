-- Migration 13, from ae50397 (N8): friction counts, NULL (not 0) until the row is re-parsed.

ALTER TABLE sessions ADD COLUMN interrupts INTEGER;
ALTER TABLE sessions ADD COLUMN tool_errors INTEGER;
ALTER TABLE sessions ADD COLUMN ask_user_questions INTEGER;
ALTER TABLE sessions ADD COLUMN corrections INTEGER;
