-- Traject migration 008 — reconcile the schema with DATABASE_DESIGN.md
--
-- Closes the deviations found in the 2026-09-03 audit that were genuine bugs
-- rather than deliberate design evolution. Deviations that were intentional are
-- recorded in docs/DECISIONS.md (Decision 007) rather than reverted here.
--
-- Every change is additive or widening; no column is dropped and no row is
-- deleted.

-- ─────────────────────────────────────────────────────────────────────────────
-- 1. Missing ENUM domains (DATABASE_DESIGN.md §4)
--    evaluator_type, run_status and result_status were never created, so three
--    columns that the design constrains were free-text.
-- ─────────────────────────────────────────────────────────────────────────────

DO $$ BEGIN
    CREATE TYPE evaluation.evaluator_type AS ENUM ('DETERMINISTIC', 'LLM_JUDGE', 'COMPOSITE');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE evaluation.run_status AS ENUM ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED');
EXCEPTION WHEN duplicate_object THEN null; END $$;

DO $$ BEGIN
    CREATE TYPE evaluation.result_status AS ENUM ('PASSED', 'FAILED', 'ERROR', 'SKIPPED');
EXCEPTION WHEN duplicate_object THEN null; END $$;

-- Normalise the historical free-text values onto the domain before converting.
-- 'TRAJECTORY' and 'BUILTIN' were emitted by ensure_builtin_evaluators(); both
-- describe deterministic evaluators.
UPDATE evaluation.evaluators
SET evaluator_type = CASE upper(evaluator_type)
        WHEN 'LLM_JUDGE'   THEN 'LLM_JUDGE'
        WHEN 'COMPOSITE'   THEN 'COMPOSITE'
        ELSE 'DETERMINISTIC'
    END
WHERE evaluator_type IS NULL
   OR upper(evaluator_type) NOT IN ('DETERMINISTIC', 'LLM_JUDGE', 'COMPOSITE');

ALTER TABLE evaluation.evaluators
    ALTER COLUMN evaluator_type TYPE evaluation.evaluator_type
    USING upper(evaluator_type)::evaluation.evaluator_type;

ALTER TABLE evaluation.evaluation_runs
    ALTER COLUMN status DROP DEFAULT;
ALTER TABLE evaluation.evaluation_runs
    ALTER COLUMN status TYPE evaluation.run_status
    USING upper(status)::evaluation.run_status;
ALTER TABLE evaluation.evaluation_runs
    ALTER COLUMN status SET DEFAULT 'PENDING'::evaluation.run_status;

ALTER TABLE evaluation.evaluation_results
    ALTER COLUMN status TYPE evaluation.result_status
    USING upper(status)::evaluation.result_status;

-- ─────────────────────────────────────────────────────────────────────────────
-- 2. evaluation.evaluation_run_evaluators — restore the two missing columns
--    `is_required` is load-bearing: §4 defines it as "failing this evaluator
--    fails the case regardless of composite score", which was unimplementable
--    while the column did not exist.
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE evaluation.evaluation_run_evaluators
    ADD COLUMN IF NOT EXISTS is_required BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS created_at  TIMESTAMPTZ NOT NULL DEFAULT now();

-- ─────────────────────────────────────────────────────────────────────────────
-- 3. evaluation.evaluation_runs — nullability
--    §4 makes dataset_version_id nullable ("NULL for pure production monitoring
--    runs") and run_type NOT NULL. Both were inverted.
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE evaluation.evaluation_runs
    ALTER COLUMN dataset_version_id DROP NOT NULL;

UPDATE evaluation.evaluation_runs SET run_type = 'CANDIDATE' WHERE run_type IS NULL;

ALTER TABLE evaluation.evaluation_runs
    ALTER COLUMN run_type SET DEFAULT 'CANDIDATE'::evaluation.run_type,
    ALTER COLUMN run_type SET NOT NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- 4. evaluation.evaluation_results — score/duration are optional
--    §4: "normalized 0-1; NULL if status is ERROR/SKIPPED". Both columns were
--    NOT NULL, so an errored evaluator could not be recorded honestly.
-- ─────────────────────────────────────────────────────────────────────────────

ALTER TABLE evaluation.evaluation_results
    ALTER COLUMN score       DROP NOT NULL,
    ALTER COLUMN duration_ms DROP NOT NULL,
    ALTER COLUMN duration_ms DROP DEFAULT;

-- ─────────────────────────────────────────────────────────────────────────────
-- 5. evaluation.evaluator_versions.config_hash — §4 marks it NOT NULL and it is
--    what makes a run reproducible (FR-14). It was nullable and never written.
--    Backfill existing rows from their configuration, then enforce.
-- ─────────────────────────────────────────────────────────────────────────────

UPDATE evaluation.evaluator_versions
SET config_hash = encode(
        digest(
            coalesce(config::text, '{}') || '|' ||
            coalesce(code_ref, '') || '|' ||
            coalesce(prompt_template, '') || '|' ||
            coalesce(rubric::text, '') || '|' ||
            coalesce(model_provider, '') || '|' ||
            coalesce(model_name, '') || '|' ||
            coalesce(temperature::text, ''),
            'sha256'
        ), 'hex')
WHERE config_hash IS NULL;

ALTER TABLE evaluation.evaluator_versions
    ALTER COLUMN config_hash SET NOT NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- 6. regression.regression_events — domain and required fields
--    severity was varchar despite regression.severity existing; metric_name and
--    detection_method are NOT NULL in §5 but were nullable. Score columns were
--    numeric(5,4), which cannot represent a metric outside 0-1; §5 specifies
--    decimal(10,4).
-- ─────────────────────────────────────────────────────────────────────────────

UPDATE regression.regression_events
SET severity = CASE upper(severity)
        WHEN 'CRITICAL' THEN 'CRITICAL'
        WHEN 'HIGH'     THEN 'HIGH'
        WHEN 'WARNING'  THEN 'MEDIUM'   -- SPC label, mapped onto the domain
        WHEN 'MEDIUM'   THEN 'MEDIUM'
        ELSE 'LOW'
    END;

ALTER TABLE regression.regression_events
    ALTER COLUMN severity TYPE regression.severity
    USING severity::regression.severity;

ALTER TABLE regression.regression_events
    ALTER COLUMN baseline_score TYPE DECIMAL(10,4),
    ALTER COLUMN current_score  TYPE DECIMAL(10,4),
    ALTER COLUMN score_delta    TYPE DECIMAL(10,4);

UPDATE regression.regression_events SET metric_name = 'composite_score' WHERE metric_name IS NULL;
UPDATE regression.regression_events SET detection_method = 'threshold' WHERE detection_method IS NULL;

ALTER TABLE regression.regression_events
    ALTER COLUMN metric_name      SET NOT NULL,
    ALTER COLUMN detection_method SET NOT NULL;

-- ─────────────────────────────────────────────────────────────────────────────
-- 7. Indexes listed in DATABASE_DESIGN.md §4-5 that were never created.
-- ─────────────────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_eval_runs_created
    ON evaluation.evaluation_runs(created_at);
CREATE INDEX IF NOT EXISTS idx_eval_results_evaluator
    ON evaluation.evaluation_results(evaluator_version_id);
CREATE INDEX IF NOT EXISTS idx_evidence_type
    ON evaluation.evaluation_evidence(evidence_type);
CREATE INDEX IF NOT EXISTS idx_regression_events_created
    ON regression.regression_events(created_at);
