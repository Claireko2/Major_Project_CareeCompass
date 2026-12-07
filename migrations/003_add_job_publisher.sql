-- Run once in pgAdmin Query Tool against career_compass_2.
-- Idempotent and does not modify existing rows' skill data or job dates.
ALTER TABLE public.job_postings
    ADD COLUMN IF NOT EXISTS job_publisher text;

COMMENT ON COLUMN public.job_postings.job_publisher IS
    'Publisher or listing platform reported by the job source (e.g. Talent.com); distinct from employer and ingestion API';

SELECT id, title, source, job_publisher, created_at
FROM public.job_postings
ORDER BY created_at DESC
LIMIT 20;
