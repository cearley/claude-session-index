-- Queries of session_index/format_canary.py, loaded as session_index.sql.FormatSQL (A5 D3). Named parameters:
-- :kind, :value, :version (NULL when unknown), :first and :last (NULL when the transcript has no times), :session.

-- name: widen_observation
-- Widen a recorded value's times and move its sample to the latest sighting. SQLite's two-argument min and max
-- return NULL when either side is NULL, so each widening is spelled out: a NULL time never replaces a real one.
-- Every right-hand side reads the old row, so the sample check sees the old last_seen.
UPDATE format_observations SET
    first_seen = CASE WHEN :first IS NULL THEN first_seen
                      WHEN first_seen IS NULL OR :first < first_seen THEN :first ELSE first_seen END,
    sample_session_id = CASE WHEN :last IS NOT NULL AND (last_seen IS NULL OR :last >= last_seen)
                             THEN :session ELSE sample_session_id END,
    last_seen = CASE WHEN :last IS NULL THEN last_seen
                     WHEN last_seen IS NULL OR :last > last_seen THEN :last ELSE last_seen END
WHERE kind = :kind AND value = :value AND ifnull(cc_version, '') = ifnull(:version, '');

-- name: insert_observation
-- A value not yet recorded under this version (widen_observation matched no row).
INSERT INTO format_observations (kind, value, cc_version, first_seen, last_seen, sample_session_id)
VALUES (:kind, :value, :version, :first, :last, :session);
