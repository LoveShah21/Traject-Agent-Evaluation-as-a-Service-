ALTER TABLE evaluation.evaluation_results ALTER COLUMN session_id DROP NOT NULL;
ALTER TABLE evaluation.evaluation_results
    ADD CONSTRAINT evaluation_result_session_required
    CHECK (session_id IS NOT NULL OR status = 'SKIPPED');
