"""Exact standardized skill-ID matching for Career Compass V2.

Reads verified skills already saved by N3 V2. Uses PostgreSQL skills.id UUID as
identity; never compares display names or infers semantic equivalence.
Stores completed comparisons in the existing match_runs / job_matches /
skill_match_details tables. Job publisher display requires the one-column SQL migration.
"""
from __future__ import annotations

import uuid
from datetime import date
from collections import defaultdict
from typing import Any

from services.storage import _connect

ALGORITHM_VERSION = "N3V2-exact-skill-uuid-v1"
REQUIREMENT_ORDER = {"unspecified": 0, "preferred": 1, "required": 2}


def list_saved_resumes(user_id: str) -> list[dict]:
    """Show only this user's resumes with a completed extraction."""
    owner_id = uuid.UUID(str(user_id))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id::text AS resume_id,
                   r.original_file_name AS filename,
                   er.id::text AS extraction_run_id,
                   er.created_at AS extracted_at,
                   (SELECT COUNT(*) FROM public.resume_skills rs
                    WHERE rs.extraction_run_id = er.id) AS skill_count
            FROM public.resumes r
            JOIN LATERAL (
                SELECT id, created_at
                FROM public.extraction_runs
                WHERE resume_id = r.id AND status = 'completed'
                ORDER BY created_at DESC, id DESC LIMIT 1
            ) er ON TRUE
            WHERE r.user_id = %s AND r.deleted_at IS NULL
            ORDER BY er.created_at DESC, r.id DESC
            LIMIT 100
            """,
            (owner_id,),
        )
        return cur.fetchall()


def list_saved_jobs(
    keyword: str = "",
    limit: int = 200,
    *,
    min_verified_skills: int = 0,
    date_field: str = "saved",
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict]:
    """Latest completed extraction per job with optional pre-matching filters.

    date_field='posted' filters the employer's original posting timestamp;
    jobs with NULL posted_at do not match a date window.
    date_field='saved' filters the first time a job entered Career Compass.
    Both date windows use Vancouver local calendar days, inclusive of both endpoints.
    Skills are distinct verified taxonomy skill IDs, not evidence mentions.
    """
    if date_field not in {"posted", "saved"}:
        raise ValueError("date_field must be 'posted' or 'saved'")
    if not isinstance(min_verified_skills, int) or min_verified_skills < 0:
        raise ValueError("min_verified_skills must be a non-negative integer")
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ValueError("Start date must not be after end date")

    # The SQL expression comes ONLY from these two hardcoded strings.
    # No user-supplied SQL identifiers are interpolated.
    date_expr = "jp.posted_at" if date_field == "posted" else "jp.created_at"
    pattern = f"%{keyword.strip()}%"
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            f"""
            SELECT jp.id::text AS job_id, jp.title, jp.source,
                   COALESCE(c.name, '') AS company,
                   COALESCE(jp.job_publisher, '') AS job_publisher,
                   COALESCE(jp.location_text, '') AS location,
                   COALESCE(jp.source_url, '') AS source_url,
                   jp.posted_at, jp.created_at AS saved_at,
                   recent.id::text AS job_extraction_run_id,
                   recent.skill_count
            FROM public.job_postings jp
            LEFT JOIN public.companies c ON c.id = jp.company_id
            JOIN LATERAL (
                SELECT jer.id, jer.created_at,
                       (SELECT COUNT(DISTINCT js.skill_id)
                        FROM public.job_skills js
                        WHERE js.job_extraction_run_id = jer.id) AS skill_count
                FROM public.job_description_versions jdv
                JOIN public.job_extraction_runs jer
                     ON jer.description_version_id = jdv.id
                WHERE jdv.job_id = jp.id AND jer.status = 'completed'
                ORDER BY jer.created_at DESC, jer.id DESC
                LIMIT 1
            ) recent ON TRUE
            WHERE jp.is_active IS TRUE
              AND (jp.title ILIKE %s OR c.name ILIKE %s)
              AND recent.skill_count >= %s
              AND (%s::date IS NULL OR ({date_expr} AT TIME ZONE 'America/Vancouver')::date >= %s::date)
              AND (%s::date IS NULL OR ({date_expr} AT TIME ZONE 'America/Vancouver')::date <= %s::date)
            ORDER BY jp.created_at DESC,
                     recent.created_at DESC, jp.id DESC
            LIMIT %s
            """,
            (
                pattern, pattern, min_verified_skills,
                start_date, start_date, end_date, end_date,
                min(max(int(limit), 1), 200),
            ),
        )
        return cur.fetchall()


def score_job(resume_skills: list[dict], job_skills: list[dict]) -> dict[str, Any]:
    """Pure calculation: coverage = distinct matched job skills / distinct job skills.

    The job skill is the denominator; additional resume skills are not penalized.
    Duplicate job skill IDs (across requirement types) count once, taking the
    strongest explicit requirement. No model inference or fuzzy match occurs.
    """
    resume_by_id = {str(r["skill_id"]): r for r in resume_skills}
    job_by_id: dict[str, dict] = {}
    for row in job_skills:
        skill_id = str(row["skill_id"])
        incoming = row.get("requirement_type") or "unspecified"
        incoming = incoming if incoming in REQUIREMENT_ORDER else "unspecified"
        previous = job_by_id.get(skill_id)
        if previous is None or REQUIREMENT_ORDER[incoming] > REQUIREMENT_ORDER.get(
            previous.get("requirement_type"), 0
        ):
            job_by_id[skill_id] = {**row, "requirement_type": incoming}

    details: list[dict] = []
    required_total = required_matched = matched = 0
    for skill_id, job_row in sorted(job_by_id.items(), key=lambda p: (p[1].get("skill_name") or "").lower()):
        resume_row = resume_by_id.get(skill_id)
        is_match = resume_row is not None
        matched += int(is_match)
        is_required = job_row["requirement_type"] == "required"
        required_total += int(is_required)
        required_matched += int(is_required and is_match)
        details.append({
            "skill_id": skill_id,  # internal PostgreSQL UUID, for joining only
            "library_key": job_row.get("library_key", ""),
            "skill_name": job_row.get("skill_name", ""),
            "requirement_type": job_row["requirement_type"],
            "status": "Matched" if is_match else "Missing",
            "job_skill_id": str(job_row["job_skill_id"]),
            "resume_skill_id": str(resume_row["resume_skill_id"]) if resume_row else None,
            "evidence": job_row.get("evidence_text") or "",
        })

    job_total = len(details)
    return {
        "total_job_skills": job_total,
        "matched_count": matched,
        "missing_count": job_total - matched,
        "coverage_percent": round(100.0 * matched / job_total, 1) if job_total else None,
        "required_total": required_total,
        "required_matched": required_matched,
        "required_coverage": round(100.0 * required_matched / required_total, 1)
        if required_total else None,
        "evidence_warning": job_total < 5,
        "details": details,
    }


def match_selected_jobs(
    *, user_id: str, resume_extraction_run_id: str,
    job_extraction_run_ids: list[str], save: bool = True,
) -> dict[str, Any]:
    """Compare selected jobs and optionally persist ranked results atomically."""
    owner_id = uuid.UUID(str(user_id))
    resume_run_id = uuid.UUID(str(resume_extraction_run_id))
    job_run_ids = list(dict.fromkeys(uuid.UUID(str(k)) for k in job_extraction_run_ids))
    if not job_run_ids:
        raise ValueError("Select at least one job")
    if len(job_run_ids) > 100:
        raise ValueError("Compare at most 100 jobs in one run")

    with _connect() as conn, conn.cursor() as cur:
        # Owner check: never allow a different user's resume extraction.
        cur.execute(
            """
            SELECT er.id FROM public.extraction_runs er
            JOIN public.resumes r ON r.id = er.resume_id
            WHERE er.id = %s AND er.status = 'completed'
              AND r.user_id = %s AND r.deleted_at IS NULL
            """,
            (resume_run_id, owner_id),
        )
        if not cur.fetchone():
            raise ValueError("Saved resume extraction not found for this user")

        cur.execute(
            """
            SELECT rs.id::text AS resume_skill_id,
                   rs.skill_id::text AS skill_id
            FROM public.resume_skills rs
            WHERE rs.extraction_run_id = %s
            """,
            (resume_run_id,),
        )
        resume_skills = cur.fetchall()

        cur.execute(
            """
            SELECT jer.id::text AS job_extraction_run_id,
                   jp.id::text AS job_id, jp.title,
                   COALESCE(c.name, '') AS company,
                   COALESCE(jp.job_publisher, '') AS job_publisher,
                   COALESCE(jp.location_text, '') AS location,
                   COALESCE(jp.source_url, '') AS source_url
            FROM public.job_extraction_runs jer
            JOIN public.job_description_versions jdv ON jdv.id = jer.description_version_id
            JOIN public.job_postings jp ON jp.id = jdv.job_id
            LEFT JOIN public.companies c ON c.id = jp.company_id
            WHERE jer.status = 'completed' AND jer.id = ANY(%s::uuid[])
            """,
            (job_run_ids,),
        )
        job_rows = cur.fetchall()
        if len(job_rows) != len(job_run_ids):
            raise ValueError("One or more selected jobs have no completed extraction")

        cur.execute(
            """
            SELECT js.id::text AS job_skill_id,
                   js.job_extraction_run_id::text AS job_extraction_run_id,
                   js.skill_id::text AS skill_id,
                   js.requirement_type, js.evidence_text,
                   s.library_key, s.name AS skill_name
            FROM public.job_skills js
            JOIN public.skills s ON s.id = js.skill_id
            WHERE js.job_extraction_run_id = ANY(%s::uuid[])
            """,
            (job_run_ids,),
        )
        job_skills_by_run = defaultdict(list)
        for row in cur.fetchall():
            job_skills_by_run[row["job_extraction_run_id"]].append(row)

        results = []
        for job in job_rows:
            scored = score_job(resume_skills, job_skills_by_run[job["job_extraction_run_id"]])
            results.append({**job, **scored})

        # Rank by exact job skill coverage, then number of matches.
        # Jobs with zero extracted skills cannot be meaningfully ranked.
        results.sort(
            key=lambda r: (
                r["coverage_percent"] is None,
                -(r["coverage_percent"] or 0),
                -r["matched_count"],
                -r["total_job_skills"],
                r["title"].lower(),
            )
        )
        for rank, result in enumerate(results, 1):
            result["rank"] = rank if result["coverage_percent"] is not None else None

        match_run_id = None
        if save:
            from psycopg.types.json import Jsonb
            cur.execute(
                """
                INSERT INTO public.match_runs
                    (resume_extraction_run_id, algorithm_version, config)
                VALUES (%s,%s,%s) RETURNING id
                """,
                (resume_run_id, ALGORITHM_VERSION, Jsonb({
                    "score": "distinct_job_skill_coverage_percent",
                    "identity": "public.skills.id",
                    "required_preferred": "reported_separately",
                    "min_skills_evidence_warning": 5,
                })),
            )
            match_run_id = str(cur.fetchone()["id"])

            for result in results:
                cur.execute(
                    """
                    INSERT INTO public.job_matches
                        (match_run_id, job_id, job_extraction_run_id,
                         skill_coverage, recommendation_score,
                         matched_count, missing_count, rank)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id
                    """,
                    (
                        uuid.UUID(match_run_id), uuid.UUID(result["job_id"]),
                        uuid.UUID(result["job_extraction_run_id"]),
                        result["coverage_percent"], result["coverage_percent"],
                        result["matched_count"], result["missing_count"], result["rank"],
                    ),
                )
                job_match_id = cur.fetchone()["id"]
                for detail in result["details"]:
                    cur.execute(
                        """
                        INSERT INTO public.skill_match_details
                            (job_match_id, job_skill_id, resume_skill_id,
                             match_type, explanation)
                        VALUES (%s,%s,%s,%s,%s)
                        """,
                        (
                            job_match_id, uuid.UUID(detail["job_skill_id"]),
                            uuid.UUID(detail["resume_skill_id"]) if detail["resume_skill_id"] else None,
                            "exact" if detail["status"] == "Matched" else "missing",
                            "Same standardized skill ID in both extractions"
                            if detail["status"] == "Matched"
                            else "No identical standardized skill ID in saved resume",
                        ),
                    )
    return {"match_run_id": match_run_id, "resume_extraction_run_id": str(resume_run_id),
            "results": results}
