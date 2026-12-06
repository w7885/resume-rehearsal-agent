-- Platform setup, outside resume_app's structural migration contract.
-- Expired feedback is already hidden by the application. Delete within one
-- minute while PostgreSQL is available; dependent handling history cascades.
CREATE EXTENSION IF NOT EXISTS pg_cron WITH SCHEMA pg_catalog;
SELECT cron.schedule('resume-feedback-retention-30d', '* * * * *', $job$
BEGIN;
SET LOCAL statement_timeout = '10s';
SELECT pg_advisory_xact_lock(721493106311);
DELETE FROM resume_app.user_feedback
WHERE created_at <= CURRENT_TIMESTAMP - INTERVAL '30 days';
DELETE FROM cron.job_run_details
WHERE jobid = (SELECT jobid FROM cron.job WHERE jobname='resume-feedback-retention-30d')
  AND end_time < CURRENT_TIMESTAMP - INTERVAL '30 days';
COMMIT;
$job$);
