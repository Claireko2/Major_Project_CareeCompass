"""Read-only SQLAlchemy access based on the supplied 01_schema.sql.

Local synthetic demo only. An account ID is a data scope, NOT authentication.
"""
from uuid import UUID
from sqlalchemy import text


def _id(value):
    return str(UUID(str(value)))


def list_jobs(conn):
    return [dict(r) for r in conn.execute(text('''
        SELECT jp.id::text AS job_id, jp.title,
               COALESCE(c.name, '') AS company,
               latest.id::text AS job_run_id,
               latest.library_version_id::text AS library_version_id,
               latest.algorithm_version
        FROM job_postings jp
        LEFT JOIN companies c ON c.id = jp.company_id
        JOIN LATERAL (
            SELECT jer.* FROM job_extraction_runs jer
            JOIN job_description_versions jd ON jd.id = jer.description_version_id
            WHERE jd.job_id = jp.id AND jer.status = 'completed'
            ORDER BY jer.completed_at DESC NULLS LAST, jer.created_at DESC, jer.id DESC
            LIMIT 1
        ) latest ON TRUE
        WHERE jp.is_active = TRUE
        ORDER BY jp.title, jp.id
    ''')).mappings()]


def list_candidates(conn, demo_owner_id, library_version_id):
    return [dict(r) for r in conn.execute(text('''
        SELECT r.id::text AS resume_id, r.original_file_name AS label,
               latest.id::text AS resume_run_id, latest.algorithm_version,
               latest.library_version_id::text AS library_version_id
        FROM resumes r
        JOIN LATERAL (
            SELECT er.* FROM extraction_runs er
            WHERE er.resume_id = r.id AND er.status = 'completed'
              AND er.library_version_id = CAST(:library_id AS uuid)
            ORDER BY er.completed_at DESC NULLS LAST, er.created_at DESC, er.id DESC
            LIMIT 1
        ) latest ON TRUE
        WHERE r.user_id = CAST(:owner AS uuid)
          AND r.deleted_at IS NULL AND r.status <> 'deleted'
        ORDER BY r.original_file_name, r.id
    '''), {'owner': _id(demo_owner_id), 'library_id': _id(library_version_id)}).mappings()]


def get_job_skills(conn, job_id, job_run_id):
    return [dict(r) for r in conn.execute(text('''
        SELECT js.skill_id::text AS skill_id, s.name AS skill_name,
               js.requirement_type, js.evidence_text
        FROM job_skills js
        JOIN skills s ON s.id = js.skill_id
        JOIN job_extraction_runs jer ON jer.id = js.job_extraction_run_id
        JOIN job_description_versions jd ON jd.id = jer.description_version_id
        WHERE jer.id = CAST(:run_id AS uuid) AND jer.status = 'completed'
          AND jd.job_id = CAST(:job_id AS uuid)
        ORDER BY js.skill_id, js.requirement_type, js.id
    '''), {'job_id': _id(job_id), 'run_id': _id(job_run_id)}).mappings()]


def get_candidate_skills(conn, demo_owner_id, candidate, library_version_id):
    params = {'owner': _id(demo_owner_id), 'resume_id': _id(candidate['resume_id']),
              'run_id': _id(candidate['resume_run_id']), 'library_id': _id(library_version_id)}
    # Verify scope and run validity even when the run has zero skills.
    valid = conn.execute(text('''
        SELECT 1 FROM extraction_runs er JOIN resumes r ON r.id = er.resume_id
        WHERE er.id = CAST(:run_id AS uuid) AND r.id = CAST(:resume_id AS uuid)
          AND r.user_id = CAST(:owner AS uuid) AND r.deleted_at IS NULL
          AND r.status <> 'deleted' AND er.status = 'completed'
          AND er.library_version_id = CAST(:library_id AS uuid)
    '''), params).scalar()
    if not valid:
        raise ValueError('Candidate extraction is unavailable within the demo scope.')
    return [dict(r) for r in conn.execute(text('''
        SELECT rs.skill_id::text AS skill_id, s.name AS skill_name,
               COALESCE(array_agg(DISTINCT e.matched_text ORDER BY e.matched_text)
                   FILTER (WHERE e.matched_text IS NOT NULL), ARRAY[]::text[]) AS evidence
        FROM resume_skills rs
        JOIN skills s ON s.id = rs.skill_id
        JOIN extraction_runs er ON er.id = rs.extraction_run_id
        JOIN resumes r ON r.id = er.resume_id
        LEFT JOIN resume_skill_evidence e ON e.resume_skill_id = rs.id
        WHERE er.id = CAST(:run_id AS uuid) AND r.id = CAST(:resume_id AS uuid)
          AND r.user_id = CAST(:owner AS uuid) AND r.deleted_at IS NULL
          AND r.status <> 'deleted' AND er.status = 'completed'
          AND er.library_version_id = CAST(:library_id AS uuid)
        GROUP BY rs.skill_id, s.name ORDER BY s.name, rs.skill_id
    '''), params).mappings()]
