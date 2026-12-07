"""Career Compass V2 — Streamlit resume upload using verified N3 V2 SQL cache.

This page calls the SAME extraction.pipeline.extract_resume_skills() used by
`python -m tests.test_extraction`. It does not rebuild skill libraries and it
does not write to PostgreSQL. Ambiguous aliases are presented separately.

Copy to: <project root>/pages/1_Resume_Upload.py
Run from project root: streamlit run app.py
"""

from __future__ import annotations

import hashlib
import os
from services.storage import save_resume_extraction
import io
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

ALLOWED_TYPES = ["docx", "pdf", "txt"]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # Avoid unexpectedly large documents.
SESSION_KEY = "cc_n3_resume_extraction"


def _run_n3_pipeline(
    file_bytes: bytes, original_name: str, include_audit: bool
) -> tuple[dict[str, Any], list[dict[str, Any]], float]:
    """Use the proven pipeline; keep temp file only while extracting.

    The service uses the cached matcher from extraction.matcher_db. No database
    write is performed. Resolving ambiguous aliases is independent of the
    confirmed skill list, so confirmed skill counts stay unchanged.
    """
    # Import lazily so merely opening the page doesn't trigger matcher load.
    from extraction.pipeline import extract_resume_skills
    from extraction.n3_v2 import (
        extract_ambiguous_candidates,
        read_resume_segments,
    )

    suffix = Path(original_name).suffix.lower()
    if suffix not in {".docx", ".pdf", ".txt"}:
        raise ValueError("Supported resume types: DOCX, PDF, TXT")

    temp_path: Path | None = None
    start = time.perf_counter()
    try:
        # On Windows NamedTemporaryFile(delete=True) can block DOCX/PDF readers.
        with tempfile.NamedTemporaryFile(
            mode="wb", prefix="career_compass_resume_", suffix=suffix, delete=False
        ) as temp:
            temp.write(file_bytes)
            temp_path = Path(temp.name)

        result = extract_resume_skills(
            temp_path,
            include_audit=include_audit,
        )
        if not isinstance(result, dict) or "skills" not in result:
            raise TypeError(
                "The extraction pipeline must return a dictionary with a 'skills' key."
            )

        # Ambiguous phrases should never become confirmed skill IDs. The
        # N3 V2 function returns skill_id=None and the detected alias as name.
        unresolved: list[dict[str, Any]] = []
        for segment in read_resume_segments(temp_path):
            if not segment.get("eligible", True):
                continue
            unresolved.extend(
                extract_ambiguous_candidates(
                    segment["text"],
                    location=segment.get("location", ""),
                    section=segment.get("section", "OTHER"),
                )
            )
        elapsed = time.perf_counter() - start
        return result, unresolved, elapsed
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def _skill_records(result: dict[str, Any]) -> list[dict[str, Any]]:
    raw = result.get("skills", [])
    if isinstance(raw, pd.DataFrame):
        return raw.to_dict("records")
    if isinstance(raw, list):
        return raw
    raise TypeError("'skills' must be a list of dictionaries or a DataFrame")


def _skills_frame(skills: list[dict[str, Any]]) -> pd.DataFrame:
    columns = [
        "Skill ID", "Skill Name", "Source", "Methods", "Matched Terms",
        "Evidence Count", "Quality", "Review Required",
    ]
    rows = []
    for item in skills:
        rows.append({
            "Skill ID": item.get("skill_id", ""),
            "Skill Name": item.get("skill_name", ""),
            "Source": item.get("source", ""),
            "Methods": item.get("methods", ""),
            "Matched Terms": item.get("matched_terms", ""),
            "Evidence Count": item.get("evidence_count", len(item.get("evidence") or [])),
            "Quality": item.get("quality_status", ""),
            "Review Required": bool(item.get("review_required", False)),
        })
    return pd.DataFrame(rows, columns=columns)


def _ambiguous_frame(unresolved: list[dict[str, Any]]) -> pd.DataFrame:
    """Aggregate evidence without assigning skill IDs to unresolved aliases."""
    grouped: dict[str, dict[str, Any]] = {}
    for item in unresolved:
        alias = str(item.get("skill_name") or item.get("matched_term") or "").strip()
        if not alias:
            continue
        key = alias.casefold()
        if key not in grouped:
            grouped[key] = {
                "Alias": alias,
                "Resolution": "AMBIGUOUS",
                "Skill ID": None,
                "Occurrences": 0,
                "Sections": set(),
                "Candidate Skill IDs": set(),
            }
        entry = grouped[key]
        entry["Occurrences"] += 1
        entry["Sections"].add(str(item.get("section", "OTHER")))
        entry["Candidate Skill IDs"].update(
            str(v) for v in (item.get("candidate_skill_ids") or [])
        )

    rows = []
    for entry in grouped.values():
        rows.append({
            "Alias": entry["Alias"],
            "Resolution": entry["Resolution"],
            "Skill ID": None,
            "Occurrences": entry["Occurrences"],
            "Sections": " | ".join(sorted(entry["Sections"])),
            "Candidate Skill IDs": " | ".join(sorted(entry["Candidate Skill IDs"])),
        })
    return pd.DataFrame(
        rows,
        columns=[
            "Alias", "Resolution", "Skill ID", "Occurrences",
            "Sections", "Candidate Skill IDs",
        ],
    )


def _csv_bytes(frame: pd.DataFrame) -> bytes:
    # Preserve Unicode and make Excel-friendly CSV files.
    # Neutralize formula-like cells when opened in a spreadsheet.
    safe = frame.copy()
    for column in safe.columns:
        if safe[column].dtype == "object":
            safe[column] = safe[column].map(
                lambda v: "'" + v if isinstance(v, str)
                and v.lstrip().startswith(("=", "+", "-", "@")) else v
            )
    return safe.to_csv(index=False).encode("utf-8-sig")


def _evidence_frame(item: dict[str, Any]) -> pd.DataFrame:
    evidence = item.get("evidence", [])
    if not isinstance(evidence, list):
        return pd.DataFrame()
    rows = []
    for entry in evidence:
        if not isinstance(entry, dict):
            continue
        rows.append({
            "Section": entry.get("section", ""),
            "Location": entry.get("location", ""),
            "Matched Text": entry.get("matched_term", ""),
            "Method": entry.get("match_type", ""),
            "Sentence": entry.get("sentence", ""),
        })
    return pd.DataFrame(rows)


st.title("Resume Upload & Skill Extraction")
st.caption("N3 V2 · PostgreSQL-preprocessed library · cached FlashText matcher")

st.write(
    "Upload a resume to extract verified skill IDs using the same pipeline "
    "as `python -m tests.test_extraction`. Unresolved aliases are shown "
    "separately without assigning an arbitrary skill ID."
)

upload = st.file_uploader(
    "Choose a resume", type=ALLOWED_TYPES, accept_multiple_files=False,
    help="PDF, DOCX, or TXT. Maximum 10 MB."
)
include_audit = st.checkbox(
    "Include detailed N3 candidate audit (slower)", value=False,
    help="Optional developer diagnostic; not needed for normal extraction."
)

if upload is None:
    st.info("Upload a resume to begin.")
    st.stop()

file_bytes = upload.getvalue()
if not file_bytes:
    st.warning("This file is empty.")
    st.stop()
if len(file_bytes) > MAX_UPLOAD_BYTES:
    st.error("The resume exceeds the 10 MB limit.")
    st.stop()

fingerprint = hashlib.sha256(file_bytes).hexdigest()
signature = (fingerprint, upload.name, include_audit)
run_clicked = st.button("Extract Skills", type="primary")

if run_clicked:
    try:
        with st.spinner("Extracting verified skills using the cached N3 V2 matcher..."):
            result, unresolved, elapsed = _run_n3_pipeline(
                file_bytes, upload.name, include_audit
            )
        st.session_state[SESSION_KEY] = {
            "signature": signature,
            "result": result,
            "unresolved": unresolved,
            "elapsed": elapsed,
        }
    except Exception as exc:
        st.session_state.pop(SESSION_KEY, None)
        st.error(f"Skill extraction failed: {exc}")
        with st.expander("Technical details"):
            st.exception(exc)
        st.stop()

stored = st.session_state.get(SESSION_KEY)
if not stored or stored.get("signature") != signature:
    st.info("Click **Extract Skills** to process this resume.")
    st.stop()

result = stored["result"]
skills = _skill_records(result)
unresolved = stored["unresolved"]
skills_df = _skills_frame(skills)
ambiguous_df = _ambiguous_frame(unresolved)
summary = result.get("summary", {}) or {}

st.success("Skill extraction completed.")
m1, m2, m3 = st.columns(3)
m1.metric("Verified skills", len(skills_df))
m2.metric("Ambiguous aliases", len(ambiguous_df))
m3.metric("End-to-end time", f"{stored['elapsed']:.2f} s")

verified_tab, ambiguous_tab, evidence_tab = st.tabs(
    ["Verified Skills", "Ambiguous Aliases", "Evidence & Audit"]
)

with verified_tab:
    st.subheader("Extracted skills")
    if skills_df.empty:
        st.warning("No verified skills were detected.")
    else:
        st.dataframe(skills_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Download verified skills (CSV)",
            data=_csv_bytes(skills_df),
            file_name=f"{Path(upload.name).stem}_verified_skills.csv",
            mime="text/csv",
        )

with ambiguous_tab:
    st.subheader("Aliases needing review")
    st.caption(
        "These aliases are not included in the verified skill count. "
        "Their skill IDs remain unassigned."
    )
    if ambiguous_df.empty:
        st.info("No unresolved ambiguous aliases detected.")
    else:
        st.dataframe(ambiguous_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Download ambiguous aliases (CSV)",
            data=_csv_bytes(ambiguous_df),
            file_name=f"{Path(upload.name).stem}_ambiguous_aliases.csv",
            mime="text/csv",
        )

with evidence_tab:
    st.subheader("Detection evidence")
    if skills:
        labels = [
            f"{s.get('skill_name', 'Unknown')} [{s.get('skill_id', '')}]"
            for s in skills
        ]
        selected = st.selectbox(
            "Select a detected skill", range(len(skills)),
            format_func=lambda i: labels[i],
        )
        evidence_df = _evidence_frame(skills[selected])
        if evidence_df.empty:
            st.info("No detailed evidence is available for this skill.")
        else:
            st.dataframe(evidence_df, use_container_width=True, hide_index=True)

    if include_audit:
        # Pipeline versions may use different audit key names. Show what is
        # available without changing the verified extraction result.
        for key in ("candidate_audit", "ngram_audit", "audit"):
            audit = result.get(key)
            if audit is None:
                continue
            with st.expander(f"{key} (first 500 rows)"):
                audit_df = audit if isinstance(audit, pd.DataFrame) else pd.DataFrame(audit)
                st.dataframe(audit_df.head(500), use_container_width=True)
                st.download_button(
                    "Download complete audit (CSV)",
                    data=_csv_bytes(audit_df),
                    file_name=f"{Path(upload.name).stem}_{key}.csv",
                    mime="text/csv",
                    key=f"audit_{key}",
                )

    with st.expander("Pipeline summary"):
        st.json({
            "algorithm_version": result.get("algorithm_version", "N3 V2"),
            "filename": upload.name,
            "verified_skill_count": len(skills),
            "ambiguous_alias_count": len(ambiguous_df),
            "pipeline_summary": summary,
        })


st.divider()
st.subheader("Save extraction to PostgreSQL")
st.caption("Saves this resume, its verified skill IDs and evidence, and unresolved aliases.")

# In a real login flow, replace this fallback with your authenticated user's UUID.
# Do NOT accept an arbitrary user ID supplied by a browser or API client.
user_id = st.session_state.get("auth_user_id") or os.getenv("CC_DEV_USER_ID")
save_key = f"cc_saved_resume_{signature[0]}"  # keyed by file checksum

if not user_id:
    st.warning("Set CC_DEV_USER_ID (existing app_users UUID) for local testing, or sign in.")
elif st.session_state.get(save_key):
    st.success(f"Saved: {st.session_state[save_key]}")
else:
    if st.button("Save resume and extracted skills", type="primary"):
        try:
            with st.spinner("Saving extraction to PostgreSQL..."):
                saved = save_resume_extraction(
                    file_bytes=file_bytes,
                    original_name=upload.name,
                    user_id=str(user_id),
                    extraction={"skills": skills, "ambiguous": unresolved},
                    processing_ms=int(stored["elapsed"] * 1000),
                )
            st.session_state[save_key] = saved
            st.success(f"Saved {saved['skills_saved']} skills to PostgreSQL")
            st.json(saved)
        except Exception as exc:
            st.error(f"Database save failed: {exc}")
            st.exception(exc)

