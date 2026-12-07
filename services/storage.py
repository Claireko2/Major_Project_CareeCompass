"""Transactional PostgreSQL persistence for N3 V2 extractions.

Run the included migration first. Source skill IDs (ESCO / Lightcast) are
resolved to public.skills.id UUIDs before any foreign-key insert.
"""
from __future__ import annotations

import hashlib
import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

ALGORITHM_VERSION = "N3-V2.5.1-ETL-Prototype"
UPLOAD_ROOT = PROJECT_ROOT / "data" / "private_uploads"

def _matcher_config():

    from extraction.matcher_db import (
        get_matcher,
        cache_info
    )

    state = get_matcher()

    return {
        "matcher": "N3 V2 cached PostgreSQL",
        "cache_file": Path(
            cache_info()["path"]
        ).name,
        "cache_built_at": state.built_at,
        "matcher_rule": state.rule_version,
        "context_rule": state.contextual_rule_version,
        "overlap_rule": "v2.6-span-1",
        "active_skills": state.skill_count,
        "alias_count": state.alias_count
    }

def _connect():
    import psycopg
    from psycopg.rows import dict_row

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise RuntimeError("DATABASE_URL is not set in your project .env")
    return psycopg.connect(dsn, row_factory=dict_row)


def _library_version(cursor) -> uuid.UUID:
    """Never silently associate an extraction with an arbitrary library version."""
    configured = os.environ.get("CC_LIBRARY_VERSION_ID")
    if configured:
        version_id = uuid.UUID(configured)
        cursor.execute(
            "SELECT id FROM public.skill_library_versions "
            "WHERE id = %s AND status = 'ready'", (version_id,)
        )
        row = cursor.fetchone()
        if not row:
            raise ValueError("CC_LIBRARY_VERSION_ID must refer to a ready library version")
        return row["id"]

    cursor.execute("SELECT id FROM public.skill_library_versions WHERE status = 'ready'")
    rows = cursor.fetchall()
    if len(rows) != 1:
        raise ValueError(
            f"Found {len(rows)} ready library versions. Set CC_LIBRARY_VERSION_ID "
            "to the UUID of the version used to build the N3 matcher."
        )
    return rows[0]["id"]


def _skill_map(cursor, skills: list[dict]) -> dict[str, dict]:
    """Map ESCO/Lightcast library_key to the SQL skill UUID and concept UUID."""
    keys = sorted({str(s["skill_id"]) for s in skills if s.get("skill_id")})
    if not keys:
        return {}
    cursor.execute(
        "SELECT id, library_key, concept_id FROM public.skills "
        "WHERE library_key = ANY(%s) AND is_active IS TRUE", (keys,)
    )
    records = {row["library_key"]: row for row in cursor.fetchall()}
    missing = set(keys) - set(records)
    if missing:
        raise ValueError(
            "Extracted IDs are absent from active SQL skills. Reconcile the "
            f"matcher cache before saving: {sorted(missing)[:8]}"
        )
    return records


def _methods(skill: dict) -> list[str]:
    value = skill.get("methods") or ""
    if isinstance(value, (list, set, tuple)):
        return sorted({str(x).strip() for x in value if str(x).strip()})
    return sorted({x.strip() for x in str(value).split("|") if x.strip()})


def _evidence(skill: dict) -> list[dict]:
    evidence = skill.get("evidence") or []
    return [e for e in evidence if isinstance(e, dict)]


def _save_unresolved(cursor, table: str, fk_column: str, run_id: uuid.UUID,
                     ambiguous: list[dict]) -> int:
    from psycopg.types.json import Jsonb

    if table not in {"resume_unresolved_aliases", "job_unresolved_aliases"}:
        raise ValueError("Invalid unresolved table")
    if fk_column not in {"extraction_run_id", "job_extraction_run_id"}:
        raise ValueError("Invalid unresolved FK")

    n = 0
    seen = set()
    for row in ambiguous:
        alias = str(row.get("skill_name") or row.get("matched_term") or "").strip()
        if not alias:
            continue
        location = str(row.get("location") or "")
        sentence = str(row.get("sentence") or "")
        if (alias, location, sentence) in seen:
            continue
        seen.add((alias, location, sentence))
        candidates = [str(k) for k in (row.get("candidate_skill_ids") or [])]
        if table == "resume_unresolved_aliases":
            cursor.execute(
                "INSERT INTO public.resume_unresolved_aliases "
                "(extraction_run_id, alias_text, section, location, sentence, candidate_library_keys) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, alias, row.get("section"), location, sentence, Jsonb(candidates)),
            )
        else:
            cursor.execute(
                "INSERT INTO public.job_unresolved_aliases "
                "(job_extraction_run_id, alias_text, location, sentence, candidate_library_keys) "
                "VALUES (%s, %s, %s, %s, %s)",
                (run_id, alias, location, sentence, Jsonb(candidates)),
            )
        n += 1
    return n


def save_resume_extraction(*, file_bytes: bytes, original_name: str,
                           user_id: str, extraction: dict,
                           processing_ms: int | None = None) -> dict:
    """Save file, resume, segments, run, skills, and evidence atomically in SQL.

    The file itself is placed in a private local folder; the schema stores only
    storage_key. For production, replace local storage with private object storage.
    """
    from psycopg.types.json import Jsonb
    from extraction.n3_v2 import read_resume_segments

    suffix = Path(original_name).suffix.lower()
    types = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".pdf": "application/pdf", ".txt": "text/plain"}
    if suffix not in types:
        raise ValueError("Only .docx, .pdf, and .txt files are supported")
    if not file_bytes or len(file_bytes) > 10 * 1024 * 1024:
        raise ValueError("Resume must be nonempty and no larger than 10 MB")

    actual_user_id = uuid.UUID(str(user_id))
    resume_id = uuid.uuid4()
    storage_key = f"resumes/{resume_id}{suffix}"
    destination = UPLOAD_ROOT / storage_key
    destination.parent.mkdir(parents=True, exist_ok=True)
    # No path component is taken from the client-provided filename.
    if destination.exists():
        raise FileExistsError(destination)
    destination.write_bytes(file_bytes)

    try:
        segments = read_resume_segments(destination)
        skills = extraction.get("skills") or []
        unresolved = extraction.get("ambiguous") or []
        with _connect() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM public.app_users WHERE id = %s", (actual_user_id,))
                if not cur.fetchone():
                    raise ValueError("User does not exist in app_users; configure a real authenticated user")
                library_version_id = _library_version(cur)
                ids = _skill_map(cur, skills)
                cur.execute(
                    "INSERT INTO public.resumes "
                    "(id, user_id, original_file_name, storage_key, mime_type, file_sha256, size_bytes, status) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,'completed')",
                    (resume_id, actual_user_id, Path(original_name).name,
                     storage_key, types[suffix], hashlib.sha256(file_bytes).hexdigest(), len(file_bytes)),
                )
                segment_ids = {}
                for n, seg in enumerate(segments):
                    cur.execute(
                        "INSERT INTO public.resume_segments "
                        "(resume_id, segment_index, section, location, text_content, eligible) "
                        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING id",
                        (resume_id, n, seg.get("section", "OTHER"),
                         seg.get("location", ""), seg["text"], bool(seg.get("eligible", True))),
                    )
                    segment_ids[(seg.get("section", "OTHER"), seg.get("location", ""))] = cur.fetchone()["id"]

                cur.execute(
                    "INSERT INTO public.extraction_runs "
                    "(resume_id, library_version_id, algorithm_version, config, status, "
                    "processing_ms, started_at, completed_at) "
                    "VALUES (%s,%s,%s,%s,'completed',%s,now(),now()) RETURNING id",
                    (resume_id, library_version_id, ALGORITHM_VERSION,
                     Jsonb(_matcher_config()), processing_ms),
                )
                run_id = cur.fetchone()["id"]
                evidence_rows = 0
                for skill in skills:
                    source_id = str(skill["skill_id"])
                    skill_db = ids[source_id]
                    evidence = _evidence(skill)
                    cur.execute(
                        "INSERT INTO public.resume_skills "
                        "(extraction_run_id, skill_id, concept_id, methods, confidence, evidence_count) "
                        "VALUES (%s,%s,%s,%s,NULL,%s) RETURNING id",
                        (run_id, skill_db["id"], skill_db["concept_id"], _methods(skill), len(evidence)),
                    )
                    resume_skill_id = cur.fetchone()["id"]
                    for e in evidence:
                        cur.execute(
                            "INSERT INTO public.resume_skill_evidence "
                            "(resume_skill_id, segment_id, matched_text, sentence, section, "
                            "location, match_method, metadata) "
                            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                            (resume_skill_id,
                             segment_ids.get((e.get("section", "OTHER"), e.get("location", ""))),
                             str(e.get("matched_term") or ""), e.get("sentence"),
                             e.get("section"), e.get("location"), e.get("match_type"),
                             Jsonb({"alias_quality": e.get("alias_quality"),
                                    "overlap_status": e.get("overlap_status"),
                                    "overlap_reason": e.get("overlap_reason")})),
                        )
                        evidence_rows += 1
                unresolved_count = _save_unresolved(
                    cur, "resume_unresolved_aliases", "extraction_run_id", run_id, unresolved
                )
            # psycopg commits at context exit if no exception
        return {"resume_id": str(resume_id), "extraction_run_id": str(run_id),
                "skills_saved": len(skills), "evidence_saved": evidence_rows,
                "unresolved_saved": unresolved_count, "storage_key": storage_key}
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def save_job_extraction(*, title: str, description: str, skills: list[dict],
                        ambiguous: list[dict], source: str = "manual",
                        external_job_id: str | None = None, company: str | None = None,
                        location: str | None = None, source_url: str | None = None,
                        job_publisher: str | None = None,
                        processing_ms: int | None = None) -> dict:
    """Upsert posting, retain versioned description, save verified skills and aliases."""
    from psycopg.types.json import Jsonb

    title, description, source = title.strip(), description.strip(), source.strip()
    if not title or not description or not source:
        raise ValueError("Title, description, and source are required")
    digest = hashlib.sha256(description.encode("utf-8")).hexdigest()
    if not external_job_id:
        identity = "|".join([source, source_url or "", title, company or "", location or ""])
        external_job_id = "local-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]

    with _connect() as conn:
        with conn.cursor() as cur:
            library_version_id = _library_version(cur)
            skill_ids = _skill_map(cur, skills)
            company_id = None
            if company and company.strip():
                name = company.strip()
                cur.execute(
                    "INSERT INTO public.companies (name, normalized_name) "
                    "VALUES (%s,%s) ON CONFLICT (normalized_name) "
                    "DO UPDATE SET name = EXCLUDED.name RETURNING id",
                    (name, " ".join(name.casefold().split())),
                )
                company_id = cur.fetchone()["id"]

             
            # ======================================================
            # CHECK EXISTING JOB BY IDENTITY AND DESCRIPTION
            # ======================================================

            cur.execute(
                """
                SELECT jp.id, jp.external_job_id
                FROM public.job_postings jp
                JOIN public.job_description_versions jdv
                    ON jdv.job_id = jp.id
                WHERE jp.source = %s
                AND jp.company_id IS NOT DISTINCT FROM %s
                AND LOWER(TRIM(jp.title)) = LOWER(TRIM(%s))
                AND jdv.content_sha256 = %s
                ORDER BY jp.created_at ASC
                LIMIT 1
                """,
                (
                    source,
                    company_id,
                    title,
                    digest,
                ),
            )

            existing_job = cur.fetchone()

            if existing_job:
                return {
                    "job_id": str(existing_job["id"]),
                    "skipped": True,
                    "reason": "Identical employer, title, and description",
                    "external_job_id": external_job_id,
                }

            # Continue with your existing INSERT/UPSERT
            # when no matching description is found.


            cur.execute(
                """
                INSERT INTO public.job_postings (
                    source,
                    external_job_id,
                    company_id,
                    title,
                    location_text,
                    source_url,
                    job_publisher
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)

                ON CONFLICT (source, external_job_id)
                DO NOTHING

                RETURNING id
                """,
                (
                    source,
                    external_job_id,
                    company_id,
                    title,
                    location,
                    source_url,
                    job_publisher,
                ),
            )

            inserted_job = cur.fetchone()

            if inserted_job is None:
                return {
                    "skipped": True,
                    "reason": "Job already exists",
                    "external_job_id": external_job_id,
                }

            job_id = inserted_job["id"]

            cur.execute(
                "INSERT INTO public.job_description_versions "
                "(job_id, description, content_sha256) VALUES (%s,%s,%s) "
                "ON CONFLICT (job_id, content_sha256) "
                "DO UPDATE SET description = EXCLUDED.description RETURNING id",
                (job_id, description, digest),
            )
            desc_id = cur.fetchone()["id"]
            cur.execute(
                "INSERT INTO public.job_extraction_runs "
                "(description_version_id, library_version_id, algorithm_version, config, "
                "status, processing_ms, completed_at) "
                "VALUES (%s,%s,%s,%s,'completed',%s,now()) RETURNING id",
                (desc_id, library_version_id, ALGORITHM_VERSION,
                 Jsonb({
                            **_matcher_config(),
                            "requirements": "explicit-headings-only"
                        }), processing_ms),
            )
            run_id = cur.fetchone()["id"]
            for skill in skills:
                skill_db = skill_ids[str(skill["skill_id"])]
                evidence = _evidence(skill)
                first_sentence = next((str(e.get("sentence")) for e in evidence if e.get("sentence")), None)
                kind = skill.get("requirement_type", "unspecified")
                if kind not in {"required", "preferred", "unspecified"}:
                    kind = "unspecified"
                cur.execute(
                    "INSERT INTO public.job_skills "
                    "(job_extraction_run_id, skill_id, requirement_type, evidence_text, confidence) "
                    "VALUES (%s,%s,%s,%s,NULL)",
                    (run_id, skill_db["id"], kind, first_sentence),
                )
            unresolved_count = _save_unresolved(
                cur, "job_unresolved_aliases", "job_extraction_run_id", run_id, ambiguous
            )
    return {"job_id": str(job_id), "description_version_id": str(desc_id),
            "job_extraction_run_id": str(run_id), "skills_saved": len(skills),
            "unresolved_saved": unresolved_count}
