"""
Career Compass prototype resume extraction pipeline.

Uses the frozen N3 matcher and the same processing
sequence as the batch resume evaluation.
"""

from pathlib import Path
import time

from extraction import n3_v2 as engine
from extraction.matcher_db import get_matcher


ALGORITHM_VERSION = "N3-V2.5.1-ETL-Prototype"


def extract_resume_skills(
    file_path,
    include_audit=False
):

    path = Path(file_path)

    if not path.is_file():
        raise FileNotFoundError(path)

    if path.suffix.lower() not in {
        ".docx", ".pdf", ".txt"
    }:
        raise ValueError("Unsupported resume format")

    state = get_matcher()

    # Phase 1: Parse document and sections

    start = time.perf_counter()

    segments = engine.read_resume_segments(path)

    parse_finished = time.perf_counter()

    eligible_segments = [
        segment
        for segment in segments
        if segment.get("eligible", True)
        and str(segment.get("text", "")).strip()
    ]

    if not eligible_segments:
        raise ValueError(
            "No eligible resume text found"
        )

    # Phase 2: Exact, compact and contextual matching

    candidates = []
    contextual_audit = []

    for segment in eligible_segments:

        local_context = []

        matches = engine.extract_exact_candidates(
            segment["text"],
            location=segment["location"],
            section=segment["section"],
            contextual_audit=local_context
        )

        candidates.extend(matches)

        if include_audit:
            contextual_audit.extend(local_context)

    # Phase 3: Consolidate verified canonical skills

    skills = engine.consolidate_exact_matches(
        candidates
    )

    finished = time.perf_counter()

    result = {
        "algorithm_version": ALGORITHM_VERSION,

        "skills": skills,

        "segments": segments,

        "summary": {
            "filename": path.name,
            "segment_count": len(eligible_segments),
            "skill_count": len(skills),

            "parse_ms": round(
                (parse_finished - start) * 1000,
                2
            ),

            "extraction_ms": round(
                (finished - parse_finished) * 1000,
                2
            ),

            "matcher_rule": state.rule_version,
            "matcher_built_at": state.built_at,
            "library_skill_count": state.skill_count,
            "library_alias_count": state.alias_count
        }
    }

    if include_audit:
        result["candidate_audit"] = candidates
        result["context_audit"] = contextual_audit

    return result
