"""Career Compass V2 — review saved resumes, N3 V2 skills and evidence.

Copy to: <Career_Compass_V2>/pages/5_Saved_Resumes.py
Run: python -m streamlit run app.py

Read-only: uses existing PostgreSQL tables, does not rerun extraction.
Only shows the current authenticated user (or CC_DEV_USER_ID in local mode).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from services.storage import _connect, UPLOAD_ROOT


# ---------------------------------------------------------------------
# Database reads: existing tables from 01_schema.sql
# ---------------------------------------------------------------------

def list_resumes(user_id: uuid.UUID) -> list[dict]:
    """One row per resume, including its latest completed extraction."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id::text AS resume_id,
                   r.original_file_name AS filename,
                   r.created_at AS uploaded_at,
                   r.status AS resume_status,
                   r.mime_type, r.size_bytes, r.storage_key,
                   recent.id::text AS latest_run_id,
                   recent.created_at AS extracted_at,
                   COALESCE(recent.skill_count, 0) AS skill_count
            FROM public.resumes r
            LEFT JOIN LATERAL (
                SELECT er.id, er.created_at,
                       (SELECT COUNT(*) FROM public.resume_skills rs
                        WHERE rs.extraction_run_id = er.id) AS skill_count
                FROM public.extraction_runs er
                WHERE er.resume_id = r.id AND er.status = 'completed'
                ORDER BY er.created_at DESC, er.id DESC
                LIMIT 1
            ) recent ON TRUE
            WHERE r.user_id = %s AND r.deleted_at IS NULL
            ORDER BY r.created_at DESC, r.id DESC
            LIMIT 200
            """,
            (user_id,),
        )
        return cur.fetchall()


def list_runs(resume_id: str, user_id: uuid.UUID) -> list[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT er.id::text AS run_id, er.status,
                   er.algorithm_version, er.processing_ms,
                   er.created_at, er.completed_at,
                   (SELECT COUNT(*) FROM public.resume_skills rs
                    WHERE rs.extraction_run_id = er.id) AS skill_count
            FROM public.extraction_runs er
            JOIN public.resumes r ON r.id = er.resume_id
            WHERE er.resume_id = %s::uuid AND r.user_id = %s
              AND r.deleted_at IS NULL AND er.status = 'completed'
            ORDER BY er.created_at DESC, er.id DESC
            """,
            (resume_id, user_id),
        )
        return cur.fetchall()


def get_skills(run_id: str, user_id: uuid.UUID) -> list[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT rs.id::text AS resume_skill_id,
                   s.library_key AS skill_id, s.name AS skill_name,
                   COALESCE(s.source_label, '') AS source,
                   rs.methods, rs.evidence_count, rs.confidence,
                   COALESCE(array_agg(DISTINCT e.matched_text)
                       FILTER (WHERE e.matched_text IS NOT NULL
                                     AND e.matched_text <> ''), ARRAY[]::text[])
                       AS matched_terms,
                   COALESCE(array_agg(DISTINCT e.metadata->>'alias_quality')
                       FILTER (WHERE e.metadata->>'alias_quality' IS NOT NULL),
                       ARRAY[]::text[]) AS evidence_qualities
            FROM public.resume_skills rs
            JOIN public.skills s ON s.id = rs.skill_id
            JOIN public.extraction_runs er ON er.id = rs.extraction_run_id
            JOIN public.resumes r ON r.id = er.resume_id
            LEFT JOIN public.resume_skill_evidence e ON e.resume_skill_id = rs.id
            WHERE rs.extraction_run_id = %s::uuid
              AND er.status = 'completed' AND r.user_id = %s
              AND r.deleted_at IS NULL
            GROUP BY rs.id, s.id
            ORDER BY LOWER(s.name), s.library_key
            """,
            (run_id, user_id),
        )
        return cur.fetchall()


def get_evidence(resume_skill_id: str, run_id: str,
                 user_id: uuid.UUID) -> list[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT e.matched_text, e.match_method,
                   e.section, e.location, e.sentence,
                   e.candidate_type, e.ngram_size, e.similarity,
                   e.metadata->>'alias_quality' AS alias_quality
            FROM public.resume_skill_evidence e
            JOIN public.resume_skills rs ON rs.id = e.resume_skill_id
            JOIN public.extraction_runs er ON er.id = rs.extraction_run_id
            JOIN public.resumes r ON r.id = er.resume_id
            WHERE e.resume_skill_id = %s::uuid
              AND er.id = %s::uuid AND r.user_id = %s
              AND r.deleted_at IS NULL
            ORDER BY e.section, e.location, e.id
            """,
            (resume_skill_id, run_id, user_id),
        )
        return cur.fetchall()


def get_segments(resume_id: str, user_id: uuid.UUID) -> list[dict]:
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT seg.segment_index, seg.section,
                   seg.location, seg.text_content, seg.eligible
            FROM public.resume_segments seg
            JOIN public.resumes r ON r.id = seg.resume_id
            WHERE r.id = %s::uuid AND r.user_id = %s
              AND r.deleted_at IS NULL
            ORDER BY seg.segment_index
            """,
            (resume_id, user_id),
        )
        return cur.fetchall()


def get_unresolved(run_id: str, user_id: uuid.UUID) -> list[dict] | None:
    """None means the optional migration hasn't been applied."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT to_regclass('public.resume_unresolved_aliases') IS NOT NULL AS present")
        if not cur.fetchone()["present"]:
            return None
        cur.execute(
            """
            SELECT a.alias_text, a.section, a.location, a.sentence,
                   a.candidate_library_keys
            FROM public.resume_unresolved_aliases a
            JOIN public.extraction_runs er ON er.id = a.extraction_run_id
            JOIN public.resumes r ON r.id = er.resume_id
            WHERE a.extraction_run_id = %s::uuid AND r.user_id = %s
              AND r.deleted_at IS NULL
            ORDER BY a.alias_text, a.location
            """,
            (run_id, user_id),
        )
        return cur.fetchall()


def csv_bytes(df: pd.DataFrame) -> bytes:
    """UTF-8 CSV; protect spreadsheet programs from formula-like text."""
    cleaned = df.copy()
    for column in cleaned.columns:
        if cleaned[column].dtype == "object":
            cleaned[column] = cleaned[column].map(
                lambda x: "'" + x if isinstance(x, str)
                and x.lstrip().startswith(("=", "+", "-", "@")) else x
            )
    return cleaned.to_csv(index=False).encode("utf-8-sig")


def original_file_path(storage_key: str) -> Path | None:
    """Never use untrusted original filenames to determine local file paths."""
    root = UPLOAD_ROOT.resolve()
    path = (root / storage_key).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


# ---------------------------------------------------------------------
# Streamlit page
# ---------------------------------------------------------------------
st.title("Saved Resumes & Extracted Skills")
st.caption("PostgreSQL · N3 V2 verified skill IDs · Read-only")
st.write("Select an uploaded resume to inspect its saved skills, matching evidence, and resume text.")

# Local development mode mirrors your existing Resume Upload and Matching pages.
# In a deployed multi-user app, use a verified authenticated user ID instead.
user_id_text = st.session_state.get("auth_user_id") or os.getenv("CC_DEV_USER_ID")
if not user_id_text:
    st.error("Please sign in or set CC_DEV_USER_ID in your project .env file.")
    st.stop()
try:
    user_id = uuid.UUID(str(user_id_text))
except (TypeError, ValueError):
    st.error("The user ID is not a valid UUID. Check CC_DEV_USER_ID.")
    st.stop()

if st.button("Refresh saved resumes"):
    st.rerun()

try:
    resumes = list_resumes(user_id)
except Exception as exc:
    st.error(f"Could not load saved resumes: {exc}")
    st.stop()

if not resumes:
    st.info("No saved resumes found for this user. Upload a resume and click Save on the Resume Upload page.")
    st.stop()

search = st.text_input("Find a saved resume", placeholder="Maya Chen")
filtered = [r for r in resumes if search.casefold().strip() in r["filename"].casefold()]

st.metric("Saved resumes", len(resumes))
if not filtered:
    st.info("No resume matches that filename search.")
    st.stop()

st.dataframe(
    pd.DataFrame([{
        "File name": r["filename"],
        "Uploaded": r["uploaded_at"],
        "Status": r["resume_status"],
        "Verified skills": r["skill_count"],
        "Extracted": r["extracted_at"],
    } for r in filtered]),
    use_container_width=True,
    hide_index=True,
)

by_id = {r["resume_id"]: r for r in filtered}
selected_id = st.selectbox(
    "Select resume",
    list(by_id),
    format_func=lambda rid: (
        f"{by_id[rid]['filename']} · {by_id[rid]['skill_count']} skills"
    ),
)
resume = by_id[selected_id]

try:
    runs = list_runs(selected_id, user_id)
except Exception as exc:
    st.error(f"Could not load extraction history: {exc}")
    st.stop()

st.subheader(resume["filename"])
info_a, info_b, info_c = st.columns(3)
info_a.metric("Latest verified skills", resume["skill_count"])
info_b.metric("Size", f"{resume['size_bytes'] / 1024:.1f} KB")
info_c.metric("Completed extraction runs", len(runs))

if not runs:
    st.warning("This resume has no completed extraction yet. Its saved file information is available below.")
    selected_run = None
else:
    by_run_id = {r["run_id"]: r for r in runs}
    run_id = st.selectbox(
        "Extraction version",
        list(by_run_id),
        format_func=lambda rid: (
            f"{by_run_id[rid]['created_at']:%Y-%m-%d %H:%M} · "
            f"{by_run_id[rid]['algorithm_version']} · "
            f"{by_run_id[rid]['skill_count']} skills"
        ),
    )
    selected_run = by_run_id[run_id]
    st.caption(f"Extraction run ID: {run_id}")

if selected_run:
    try:
        skills = get_skills(run_id, user_id)
        unresolved = get_unresolved(run_id, user_id)
    except Exception as exc:
        st.error(f"Could not load saved extraction details: {exc}")
        st.stop()
else:
    skills, unresolved = [], []

skills_df = pd.DataFrame([{
    "Skill ID": s["skill_id"],          # ESCO URI / Lightcast key, not internal UUID
    "Skill Name": s["skill_name"],
    "Source": s["source"],
    "Methods": " | ".join(s["methods"] or []),
    "Matched Terms": " | ".join(sorted(s["matched_terms"] or [], key=str.casefold)),
    "Evidence Count": s["evidence_count"],
    "Evidence Quality": " | ".join(sorted(s["evidence_qualities"] or [])),
} for s in skills], columns=[
    "Skill ID", "Skill Name", "Source", "Methods", "Matched Terms",
    "Evidence Count", "Evidence Quality",
])

skills_tab, evidence_tab, ambiguous_tab, text_tab = st.tabs([
    "Verified Skills", "Skill Evidence", "Ambiguous Aliases", "Resume Text / File"
])

with skills_tab:
    st.subheader(f"Verified skills ({len(skills_df)})")
    if skills_df.empty:
        st.info("No verified skills are saved in this extraction.")
    else:
        st.dataframe(skills_df, use_container_width=True, hide_index=True)
        st.download_button(
            "Export saved skills (CSV)", csv_bytes(skills_df),
            file_name=f"{Path(resume['filename']).stem}_saved_skills.csv",
            mime="text/csv",
        )
    st.caption("Evidence quality is reconstructed from stored evidence metadata. The original UI's Review Required flag is not stored as a column.")

with evidence_tab:
    if not skills:
        st.info("No saved skill evidence for this extraction.")
    else:
        skill_by_id = {s["resume_skill_id"]: s for s in skills}
        selected_skill_id = st.selectbox(
            "Select a skill to inspect its evidence",
            list(skill_by_id),
            format_func=lambda key: skill_by_id[key]["skill_name"],
        )
        try:
            evidence = get_evidence(selected_skill_id, run_id, user_id)
            if evidence:
                st.dataframe(pd.DataFrame(evidence), use_container_width=True, hide_index=True)
            else:
                st.info("No detailed evidence rows were saved for this skill.")
        except Exception as exc:
            st.error(f"Could not load evidence: {exc}")

with ambiguous_tab:
    if unresolved is None:
        st.warning("The optional resume_unresolved_aliases table is missing. Apply the previously provided unresolved-aliases migration.")
    elif not unresolved:
        st.info("No ambiguous aliases were stored for this extraction.")
    else:
        st.caption("Ambiguous aliases have no confirmed skill ID and are not included in the verified-skill count.")
        ambiguous_rows = [{
            "Alias": r["alias_text"],
            "Section": r["section"],
            "Location": r["location"],
            "Sentence": r["sentence"],
            "Candidate Library IDs": " | ".join(r["candidate_library_keys"] or []),
        } for r in unresolved]
        st.dataframe(pd.DataFrame(ambiguous_rows), use_container_width=True, hide_index=True)

with text_tab:
    st.caption("Resume sections can include personal information. This information is visible only in the local authenticated user view.")
    try:
        segments = get_segments(selected_id, user_id)
    except Exception as exc:
        st.error(f"Could not load resume text: {exc}")
        segments = []

    if segments:
        seg_index = st.selectbox(
            "Resume section / location",
            list(range(len(segments))),
            format_func=lambda i: (
                f"{segments[i]['section']} — {segments[i]['location'] or 'Section'}"
            ),
        )
        segment = segments[seg_index]
        st.text_area(
            "Saved section text", segment["text_content"],
            height=230, disabled=True,
        )
        st.caption(f"Eligible for extraction: {bool(segment['eligible'])}")
    else:
        st.info("No text segments stored for this resume.")

    local_file = original_file_path(resume["storage_key"])
    if local_file:
        st.download_button(
            "Download original resume",
            data=local_file.read_bytes(),
            file_name=Path(resume["filename"]).name,
            mime=resume["mime_type"],
        )
    else:
        st.info("Original file is unavailable in the private local upload folder; saved text and skills may still be viewed.")

if selected_run and Path("pages/4_Job_Matching.py").is_file():
    st.divider()
    if st.button("Match this resume with saved jobs", type="primary"):
        # Same session-state key used by the existing matching page.
        st.session_state["match_resume_id"] = run_id
        st.session_state["match_resume_selector"] = run_id
        st.switch_page("pages/4_Job_Matching.py")

st.caption("Read-only view: no changes to resumes, extraction runs, or the skill library.")
