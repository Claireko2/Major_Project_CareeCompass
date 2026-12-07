-- Retain unresolved aliases without assigning an arbitrary skills.id.
-- Run once in pgAdmin after reviewing the migration.
CREATE TABLE IF NOT EXISTS public.resume_unresolved_aliases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    extraction_run_id uuid NOT NULL REFERENCES public.extraction_runs(id) ON DELETE CASCADE,
    alias_text text NOT NULL,
    section text,
    location text,
    sentence text,
    candidate_library_keys jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_resume_unresolved_run
    ON public.resume_unresolved_aliases(extraction_run_id);

CREATE TABLE IF NOT EXISTS public.job_unresolved_aliases (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_extraction_run_id uuid NOT NULL REFERENCES public.job_extraction_runs(id) ON DELETE CASCADE,
    alias_text text NOT NULL,
    location text,
    sentence text,
    candidate_library_keys jsonb NOT NULL DEFAULT '[]'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_job_unresolved_run
    ON public.job_unresolved_aliases(job_extraction_run_id);
