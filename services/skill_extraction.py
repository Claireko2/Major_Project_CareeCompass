"""Shared N3 V2 skill extraction for resumes and job-posting text.

Keeps the verified resume pipeline unchanged and uses the same cached matcher
for job postings. Import is lazy to keep Streamlit startup fast.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any


def _records(raw: Any) -> list[dict]:
    if isinstance(raw, list):
        return raw
    if hasattr(raw, "to_dict"):
        return raw.to_dict("records")
    raise TypeError("Expected a list of skill dictionaries or DataFrame")


def extract_resume(path: Path, include_audit: bool = False) -> dict:
    from extraction.pipeline import extract_resume_skills
    from extraction.n3_v2 import read_resume_segments, extract_ambiguous_candidates

    result = extract_resume_skills(Path(path), include_audit=include_audit)
    if not isinstance(result, dict) or "skills" not in result:
        raise TypeError("Pipeline must return a dict with a 'skills' entry")
    segments = read_resume_segments(Path(path))
    ambiguous = []
    for segment in segments:
        if segment.get("eligible", True):
            ambiguous.extend(extract_ambiguous_candidates(
                segment["text"],
                location=segment.get("location", ""),
                section=segment.get("section", "OTHER"),
            ))
    return {
        "skills": _records(result["skills"]),
        "ambiguous": ambiguous,
        "segments": segments,
        "summary": result.get("summary") or {},
    }


# Only classify explicit headings; do not infer "required" from nearby prose.
_REQUIRED = re.compile(
    r"^(?:required (?:skills|qualifications|experience)|requirements|must[- ]haves?)\s*:?$",
    re.I,
)
_PREFERRED = re.compile(
    r"^(?:preferred (?:skills|qualifications|experience)|nice[- ]to[- ]haves?|assets?)\s*:?$",
    re.I,
)
_GENERAL = re.compile(
    r"^(?:about (?:us|the role)|overview|job description|responsibilities|"
    r"what you(?:'|’)ll do|benefits|company|compensation)\s*:?$",
    re.I,
)
_PRIORITY = {"unspecified": 0, "preferred": 1, "required": 2}


def job_lines(description: str) -> list[dict]:
    """Return original lines annotated with conservative requirement type."""
    output = []
    current = "unspecified"
    for n, raw in enumerate(description.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if _REQUIRED.fullmatch(line):
            current = "required"
            continue
        if _PREFERRED.fullmatch(line):
            current = "preferred"
            continue
        if _GENERAL.fullmatch(line):
            current = "unspecified"
            continue
        output.append({"text": line, "location": f"Line {n}", "requirement_type": current})
    return output


def extract_job(description: str) -> dict:
    """Extract job skill IDs using the existing N3 matching algorithm.

    Only requirement classifications are new. This is not resume section parsing.
    """
    from extraction.n3_v2 import (
        extract_exact_candidates,
        extract_ambiguous_candidates,
        consolidate_exact_matches,
    )

    matches = []
    ambiguous = []
    kind_by_skill: dict[str, str] = {}
    for line in job_lines(description):
        location = line["location"]
        kind = line["requirement_type"]
        raw_matches = extract_exact_candidates(line["text"], location=location, section="OTHER")
        matches.extend(raw_matches)
        ambiguous.extend(extract_ambiguous_candidates(line["text"], location=location, section="OTHER"))
        for match in raw_matches:
            if match.get("overlap_status") == "SUPPRESSED":
                continue
            skill_id = str(match["skill_id"])
            prev = kind_by_skill.get(skill_id, "unspecified")
            if _PRIORITY[kind] > _PRIORITY[prev]:
                kind_by_skill[skill_id] = kind

    skills = consolidate_exact_matches(matches)
    for skill in skills:
        skill["requirement_type"] = kind_by_skill.get(str(skill["skill_id"]), "unspecified")
    return {"skills": skills, "ambiguous": ambiguous}
