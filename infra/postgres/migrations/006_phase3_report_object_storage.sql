-- Traject migration 006 — evaluation reports become object-storage pointers
--
-- DATABASE_DESIGN.md §5 defines regression.evaluation_reports as a pointer
-- table: `report_type`, `storage_key` and `format` are NOT NULL and the body
-- lives in object storage under reports/run_<id>/report.<format>. Migration 005
-- added those columns as nullable and nothing ever populated them, while the
-- body was written into `summary` / `report_markdown` instead.
--
-- This migration restores the intended contract:
--   * one row per (run, format) rather than one row per run,
--   * the three pointer columns NOT NULL,
--   * the two body columns retained but no longer written (see DECISIONS 005).

-- 1. Discard legacy body-only rows. These carry no storage_key, so they cannot
--    satisfy the NOT NULL contract below. Reports are derived artifacts and are
--    regenerated on the next evaluation run, so nothing source-of-truth is lost.
DELETE FROM regression.evaluation_reports WHERE storage_key IS NULL;

-- 2. A run now has one artifact per format.
ALTER TABLE regression.evaluation_reports
    DROP CONSTRAINT IF EXISTS evaluation_reports_evaluation_run_id_key;

DO $$ BEGIN
    ALTER TABLE regression.evaluation_reports
        ADD CONSTRAINT uq_eval_reports_run_format UNIQUE (evaluation_run_id, format);
EXCEPTION
    WHEN duplicate_table THEN null;
    WHEN duplicate_object THEN null;
END $$;

-- 3. Restore the NOT NULL pointer contract from DATABASE_DESIGN.md §5.
ALTER TABLE regression.evaluation_reports
    ALTER COLUMN report_type SET NOT NULL,
    ALTER COLUMN storage_key SET NOT NULL,
    ALTER COLUMN format      SET NOT NULL;

-- 4. The body columns are kept (dropping them would destroy existing rows) but
--    are no longer written by the application.
COMMENT ON COLUMN regression.evaluation_reports.summary IS
    'DEPRECATED — report bodies live in object storage; see storage_key. Retained for backward compatibility only.';
COMMENT ON COLUMN regression.evaluation_reports.report_markdown IS
    'DEPRECATED — report bodies live in object storage; see storage_key. Retained for backward compatibility only.';
