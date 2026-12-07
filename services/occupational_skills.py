"""Saved-job occupational skill demand compared with a saved resume.

Read-only; uses existing Career Compass V2 PostgreSQL tables. Role grouping is
based on job TITLE patterns, not a formal occupation taxonomy. Skill identity
is the internal skills.id UUID, never display names or ESCO/Lightcast strings.
"""
from __future__ import annotations

import re
import uuid
from typing import Any

from services.storage import _connect

# Editable role-family definitions. Titles are proxies, not official SOC/NOC codes.
ROLE_TERMS: dict[str, tuple[str, ...]] = {
    "Data Scientist": ("data scientist", "data science manager", "data science lead"),
    "Data Analyst": ("data analyst", "bi analyst", "business intelligence analyst"),
    "Data Engineer": ("data engineer", "data engineering"),
    "Analytics Engineer": ("analytics engineer",),
    "Machine Learning Engineer": (
        "machine learning engineer", "ml engineer", "mlops engineer",
    ),
    "AI Engineer": ("ai engineer", "applied ai engineer", "ai software engineer"),
    "Software Engineer": ("software engineer", "software developer"),
    "Cybersecurity Analyst": ("cybersecurity analyst", "security analyst", "soc analyst"),
}
MAX_JOBS = 2000


def title_pattern(field: str, custom_keyword: str = "") -> str:
    """Create a safe, case-insensitive PostgreSQL title-regex filter."""
    if field == "Custom title keyword":
        word = custom_keyword.strip()
        if not (2 <= len(word) <= 80):
            raise ValueError("Custom title keyword must be 2–80 characters")
        terms = (word,)
    elif field in ROLE_TERMS:
        terms = ROLE_TERMS[field]
    else:
        raise ValueError("Unknown occupational field")

    # SQL uses the regex as a bound parameter; Python escapes user input.
    alternatives = "|".join(re.escape(t).replace(r"\ ", " ") for t in terms)
    return rf"(^|[^A-Za-z0-9])({alternatives})([^A-Za-z0-9]|$)"


def list_saved_resumes(user_id: str) -> list[dict[str, Any]]:
    owner = uuid.UUID(str(user_id))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.original_file_name AS filename,
                   er.id::text AS run_id,
                   er.library_version_id::text AS library_version_id,
                   er.created_at AS extracted_at,
                   (SELECT COUNT(*) FROM public.resume_skills rs
                    WHERE rs.extraction_run_id = er.id) AS skill_count
            FROM public.resumes r
            JOIN LATERAL (
                SELECT id, library_version_id, created_at
                FROM public.extraction_runs
                WHERE resume_id = r.id AND status = 'completed'
                ORDER BY created_at DESC, id DESC LIMIT 1
            ) er ON TRUE
            WHERE r.user_id = %s AND r.deleted_at IS NULL
            ORDER BY er.created_at DESC, r.id DESC
            LIMIT 200
            """, (owner,)
        )
        return cur.fetchall()


def load_resume_skill_ids(run_id: str, user_id: str) -> set[str]:
    run = uuid.UUID(str(run_id))
    owner = uuid.UUID(str(user_id))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT er.id
            FROM public.extraction_runs er
            JOIN public.resumes r ON r.id = er.resume_id
            WHERE er.id = %s AND er.status = 'completed'
              AND r.user_id = %s AND r.deleted_at IS NULL
            """, (run, owner)
        )
        if cur.fetchone() is None:
            raise ValueError("Resume extraction not found for the current user")
        cur.execute(
            """SELECT DISTINCT skill_id::text AS skill_id
               FROM public.resume_skills
               WHERE extraction_run_id = %s""", (run,)
        )
        return {r["skill_id"] for r in cur.fetchall()}


def load_field_jobs(
    field: str,
    custom_keyword: str = "",
    source: str = "jsearch",
    location: str = "",
) -> dict[str, Any]:
    """One latest completed extraction per active posting; no model reruns."""
    if source not in {"jsearch", "All"}:
        raise ValueError("Source must be 'jsearch' or 'All'")
    pattern = title_pattern(field, custom_keyword)
    location = location.strip()[:100]
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT jp.id::text AS job_id, jp.title, jp.source,
                   COALESCE(jp.location_text, '') AS location,
                   COALESCE(c.name, '') AS company,
                   er.id::text AS run_id,
                   er.library_version_id::text AS library_version_id,
                   er.created_at AS extracted_at, er.skill_count
            FROM public.job_postings jp
            LEFT JOIN public.companies c ON c.id = jp.company_id
            JOIN LATERAL (
                SELECT jer.id, jer.library_version_id, jer.created_at,
                       (SELECT COUNT(DISTINCT js.skill_id)
                        FROM public.job_skills js
                        WHERE js.job_extraction_run_id = jer.id) AS skill_count
                FROM public.job_description_versions jdv
                JOIN public.job_extraction_runs jer
                    ON jer.description_version_id = jdv.id
                WHERE jdv.job_id = jp.id AND jer.status = 'completed'
                ORDER BY jer.created_at DESC, jer.id DESC
                LIMIT 1
            ) er ON TRUE
            WHERE jp.is_active = TRUE
              AND jp.title ~* %s
              AND (%s = 'All' OR jp.source = %s)
              AND (%s = '' OR COALESCE(jp.location_text, '') ILIKE %s)
            ORDER BY er.created_at DESC, jp.id DESC
            LIMIT %s
            """,
            (pattern, source, source, location, f"%{location}%", MAX_JOBS + 1),
        )
        records = cur.fetchall()
    return {"jobs": records[:MAX_JOBS], "truncated": len(records) > MAX_JOBS}


def load_job_skill_rows(run_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch distinct job-run / skill pairs, with required/preferred provenance."""
    if not run_ids:
        return []
    uuids = [uuid.UUID(str(rid)) for rid in run_ids]
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT js.job_extraction_run_id::text AS run_id,
                   js.skill_id::text AS skill_id,
                   s.library_key, s.name AS skill_name,
                   COALESCE(s.source_label, '') AS source_label,
                   BOOL_OR(js.requirement_type = 'required') AS is_required,
                   BOOL_OR(js.requirement_type = 'preferred') AS is_preferred
            FROM public.job_skills js
            JOIN public.skills s ON s.id = js.skill_id
            WHERE js.job_extraction_run_id = ANY(%s::uuid[])
            GROUP BY js.job_extraction_run_id, js.skill_id,
                     s.library_key, s.name, s.source_label
            """, (uuids,)
        )
        return cur.fetchall()


def summarize_demand(
    jobs: list[dict[str, Any]],
    job_skill_rows: list[dict[str, Any]],
    resume_skill_ids: set[str],
) -> list[dict[str, Any]]:
    """Count a skill once per selected job. Never infer missing concepts."""
    run_ids = {str(job["run_id"]) for job in jobs}
    sample_size = len(jobs)
    if not sample_size:
        return []

    seen_pairs: set[tuple[str, str]] = set()
    seen_required: set[tuple[str, str]] = set()
    seen_preferred: set[tuple[str, str]] = set()
    by_skill: dict[str, dict[str, Any]] = {}
    for row in job_skill_rows:
        run_id, skill_id = str(row["run_id"]), str(row["skill_id"])
        if run_id not in run_ids:
            continue
        pair = (run_id, skill_id)
        record = by_skill.setdefault(skill_id, {
            "skill_id": skill_id,
            "library_key": row.get("library_key") or "",
            "skill_name": row.get("skill_name") or "",
            "source": row.get("source_label") or "",
            "job_count": 0,
            "required_job_count": 0,
            "preferred_job_count": 0,
        })
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            record["job_count"] += 1
        if row.get("is_required") and pair not in seen_required:
            seen_required.add(pair)
            record["required_job_count"] += 1
        if row.get("is_preferred") and pair not in seen_preferred:
            seen_preferred.add(pair)
            record["preferred_job_count"] += 1

    results = []
    for record in by_skill.values():
        results.append({
            **record,
            "demand_percent": round(100 * record["job_count"] / sample_size, 1),
            "in_resume": record["skill_id"] in resume_skill_ids,
        })
    return sorted(
        results,
        key=lambda r: (-r["job_count"], -r["required_job_count"], r["skill_name"].lower()),
    )


def compare_top_skills(top_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Top-skill and posting-frequency-weighted coverage (not hiring probability)."""
    n = len(top_rows)
    matched = sum(bool(row["in_resume"]) for row in top_rows)
    total_weight = sum(int(row["job_count"]) for row in top_rows)
    matched_weight = sum(int(row["job_count"]) for row in top_rows if row["in_resume"])
    return {
        "top_count": n,
        "covered": matched,
        "missing": n - matched,
        "top_coverage_percent": round(matched / n * 100, 1) if n else None,
        "weighted_coverage_percent": round(matched_weight / total_weight * 100, 1)
        if total_weight else None,
    }
