-- Migration 010: Idempotency key for asynchronous evaluation runs
ALTER TABLE evaluation.evaluation_runs
    ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(255);

CREATE UNIQUE INDEX IF NOT EXISTS idx_eval_runs_idempotency
    ON evaluation.evaluation_runs (project_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
