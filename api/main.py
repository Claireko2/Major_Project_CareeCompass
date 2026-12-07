"""Local FastAPI job-posting ingestion with shared N3 V2 skill extraction."""
from __future__ import annotations

import os
import secrets
import time
from typing import Any

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

load_dotenv()
app = FastAPI(title="Career Compass V2 — Job Skill Extraction API", version="0.1.0")


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = os.getenv("CC_API_KEY")
    if not expected:
        raise HTTPException(status_code=503, detail="Server API key is not configured")
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid API key")


class JobInput(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(min_length=1, max_length=100000)
    company: str | None = Field(default=None, max_length=300)
    location: str | None = Field(default=None, max_length=500)
    source: str = Field(default="manual", min_length=1, max_length=100)
    external_job_id: str | None = Field(default=None, max_length=2048)
    source_url: str | None = Field(default=None, max_length=2000)
    job_publisher: str | None = Field(default=None, max_length=300)
    save: bool = True


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/jobs/extract", dependencies=[Depends(require_api_key)])
def extract_job_posting(job: JobInput) -> dict[str, Any]:
    """Accept job text; extract verified and ambiguous skills; optionally save.

    This endpoint does not fetch web pages or scrape job boards.
    """
    from services.skill_extraction import extract_job
    from services.storage import save_job_extraction

    started = time.perf_counter()
    try:
        extraction = extract_job(job.description)
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        saved = None
        if job.save:
            saved = save_job_extraction(
                title=job.title,
                description=job.description,
                company=job.company,
                location=job.location,
                source=job.source,
                external_job_id=job.external_job_id,
                source_url=job.source_url,
                job_publisher=job.job_publisher,  # NEW: persist JSearch publisher
                skills=extraction["skills"],
                ambiguous=extraction["ambiguous"],
                processing_ms=elapsed_ms,
            )
        return {
            "title": job.title,
            "verified_skill_count": len(extraction["skills"]),
            "ambiguous_detection_count": len(extraction["ambiguous"]),
            "processing_ms": elapsed_ms,
            "skills": extraction["skills"],
            "ambiguous": extraction["ambiguous"],
            "saved": saved,
        }
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
