"""Career Compass V2: upload or select a resume, rank selected saved jobs by exact skill overlap."""
from __future__ import annotations

import os
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from services.job_matching import list_saved_jobs, list_saved_resumes, match_selected_jobs
from services.storage import save_resume_extraction

load_dotenv()

st.title("Resume-to-Job Matching")
st.caption("N3 V2 standardized skill IDs · exact coverage · saved comparisons")
st.write("Choose an existing resume or upload a new one, then select saved jobs to rank.")

# Local development fallback; production users must be authenticated.
user_id = st.session_state.get("auth_user_id") or os.getenv("CC_DEV_USER_ID")
if not user_id:
    st.error("Sign in or configure CC_DEV_USER_ID to an existing app_users UUID in .env")
    st.stop()


def extract_and_save_resume(file_bytes: bytes, filename: str) -> dict:
    """Uses the SAME working N3 V2 resume pipeline and persistence function."""
    from extraction.pipeline import extract_resume_skills
    from extraction.n3_v2 import read_resume_segments, extract_ambiguous_candidates

    suffix = Path(filename).suffix.lower()
    if suffix not in {".docx", ".pdf", ".txt"}:
        raise ValueError("Supported formats: DOCX, PDF, TXT")
    if not file_bytes or len(file_bytes) > 10 * 1024 * 1024:
        raise ValueError("Resume must be nonempty and no larger than 10 MB")

    tmp_path = None
    started = time.perf_counter()
    try:
        with tempfile.NamedTemporaryFile(mode="wb", suffix=suffix, delete=False) as tmp:
            tmp.write(file_bytes)
            tmp_path = Path(tmp.name)
        extracted = extract_resume_skills(tmp_path, include_audit=False)
        raw_skills = extracted["skills"]
        skills = raw_skills.to_dict("records") if isinstance(raw_skills, pd.DataFrame) else raw_skills
        unresolved = []
        for seg in read_resume_segments(tmp_path):
            if seg.get("eligible", True):
                unresolved.extend(extract_ambiguous_candidates(
                    seg["text"], location=seg.get("location", ""),
                    section=seg.get("section", "OTHER")
                ))
        return save_resume_extraction(
            file_bytes=file_bytes, original_name=filename,
            user_id=str(user_id), extraction={"skills": skills, "ambiguous": unresolved},
            processing_ms=round((time.perf_counter() - started) * 1000),
        )
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


st.subheader("1. Choose your resume")
with st.expander("Upload a new resume", expanded=False):
    upload = st.file_uploader("PDF, DOCX or TXT", type=["pdf", "docx", "txt"], key="match_upload")
    if st.button("Extract and save this resume", type="primary", disabled=upload is None):
        try:
            with st.spinner("Extracting N3 V2 skills and saving to PostgreSQL..."):
                saved = extract_and_save_resume(upload.getvalue(), upload.name)
            st.session_state["match_resume_id"] = saved["extraction_run_id"]
            st.session_state["match_resume_selector"] = saved["extraction_run_id"]
            st.session_state["match_uploaded_notice"] = (
                f"Resume saved with {saved['skills_saved']} verified skills"
            )
            st.rerun()
        except Exception as exc:
            st.error(f"Resume extraction/save failed: {exc}")
            st.exception(exc)

if st.session_state.get("match_uploaded_notice"):
    st.success(st.session_state.pop("match_uploaded_notice"))

try:
    saved_resumes = list_saved_resumes(str(user_id))
except Exception as exc:
    st.error(f"Could not load saved resumes: {exc}")
    st.stop()

if not saved_resumes:
    st.info("No saved resume yet. Upload one above, or save one from Resume Upload.")
    st.stop()

resumes_by_id = {r["extraction_run_id"]: r for r in saved_resumes}
resume_keys = list(resumes_by_id)
selected_resume = st.selectbox(
    "Saved resume",
    options=resume_keys,
    index=resume_keys.index(st.session_state["match_resume_id"])
    if st.session_state.get("match_resume_id") in resumes_by_id else 0,
    format_func=lambda rid: (
        f"{resumes_by_id[rid]['filename']} · {resumes_by_id[rid]['skill_count']} skills "
        f"· {resumes_by_id[rid]['extracted_at']:%Y-%m-%d}"
    ),
    key="match_resume_selector",
)

st.subheader("2. Select saved jobs")

# Reset before creating controls: Streamlit does not allow changing a widget's
# session_state value after the widget is instantiated in the same run.
if st.button("Reset job filters", key="match_reset_filters"):
    st.session_state["match_job_keyword"] = ""
    st.session_state["match_min_verified_skills"] = 0
    st.session_state["match_job_date_mode"] = "Any date"
    st.rerun()

search = st.text_input(
    "Filter saved jobs by title or company",
    placeholder="e.g. Data Scientist (leave empty for all jobs)",
    key="match_job_keyword",
)

# No employer posting-date filter: most JSearch postings do not supply posted_at.
filter_left, filter_right = st.columns(2)
with filter_left:
    minimum_skills = st.slider(
        "Minimum verified skills per job",
        min_value=0, max_value=50, value=10, step=1,
        help=("Count distinct standardized skill IDs extracted from each job. "
              "Set 0 to include jobs with few or no verified skills."),
        key="match_min_verified_skills",
    )
with filter_right:
    date_mode = st.selectbox(
        "Date saved in Career Compass",
        ["Any date", "Last 7 days", "Last 30 days", "Last 90 days", "Custom range"],
        help="Filters by the date a job was first saved in PostgreSQL, not the employer's posting date.",
        key="match_job_date_mode",
    )

today = date.today()
start_date = end_date = None
if date_mode in {"Last 7 days", "Last 30 days", "Last 90 days"}:
    days = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90}[date_mode]
    start_date, end_date = today - timedelta(days=days - 1), today
elif date_mode == "Custom range":
    date_col1, date_col2 = st.columns(2)
    with date_col1:
        start_date = st.date_input(
            "From", value=today - timedelta(days=30), key="match_job_start_date",
        )
    with date_col2:
        end_date = st.date_input(
            "Through (inclusive)", value=today, key="match_job_end_date",
        )
    if start_date > end_date:
        st.error("The start date must be on or before the end date.")
        st.stop()

try:
    jobs = list_saved_jobs(
        search,
        min_verified_skills=minimum_skills,
        date_field="saved",
        start_date=start_date,
        end_date=end_date,
    )
except Exception as exc:
    st.error(f"Could not load saved jobs: {exc}")
    st.stop()

if not jobs:
    # Diagnostic: clarify when the filters excluded jobs that really exist.
    try:
        unfiltered_jobs = list_saved_jobs(
            "", min_verified_skills=0, date_field="saved"
        )
    except Exception:
        unfiltered_jobs = []

    if unfiltered_jobs:
        st.warning(
            f"No jobs match the current filters, but {len(unfiltered_jobs)} "
            "saved jobs are available (up to 200 checked). "
            "Try minimum verified skills = 0, Any date, and an empty search box; "
            "or click Reset job filters."
        )
    else:
        st.info(
            "No active saved jobs with completed extraction runs were found. "
            "Check Page 3 to confirm your jobs and completed extractions are saved."
        )
    st.stop()

st.caption(f"{len(jobs)} saved job(s) match the filters (up to 200 shown).")

# Show saved publisher, but no unreliable employer posting date.
st.dataframe(
    pd.DataFrame([{
        "Job": j["title"],
        "Company": j["company"],
        "Job Publisher": j.get("job_publisher") or "Unknown",
        "Verified skills": j["skill_count"],
        "Date saved": j.get("saved_at"),
    } for j in jobs]),
    hide_index=True,
    use_container_width=True,
)

jobs_by_run = {j["job_extraction_run_id"]: j for j in jobs}
run_ids = list(jobs_by_run)

# Drop selected jobs that no longer meet the current filters.
previous = st.session_state.get("cc_match_selected_jobs") or []
st.session_state["cc_match_selected_jobs"] = [
    rid for rid in previous if rid in jobs_by_run
][:100]

# The backend allows up to 100 jobs in one comparison.
select_all_label = (
    "Select all displayed jobs" if len(run_ids) <= 100
    else "Select first 100 displayed jobs"
)
all_col, clear_col = st.columns(2)
with all_col:
    if st.button(select_all_label, key="match_select_all"):
        st.session_state["cc_match_selected_jobs"] = run_ids[:100]
with clear_col:
    if st.button("Clear selected jobs", key="match_clear_all"):
        st.session_state["cc_match_selected_jobs"] = []
if len(run_ids) > 100:
    st.caption(
        "Matching supports up to 100 jobs per run. "
        "Use the search and filters to narrow the results, or select the first 100."
    )

def format_job_label(run_id: str) -> str:
    job = jobs_by_run[run_id]
    publisher = job.get("job_publisher") or "Unknown publisher"
    return (
        f"{job['title']} — {job['company']} · {publisher} "
        f"({job['skill_count']} verified skills)"
    )

selected_jobs = st.multiselect(
    "Jobs to compare (select one or several)",
    options=run_ids,
    key="cc_match_selected_jobs",
    format_func=format_job_label,
    max_selections=100,
)
st.caption("The percentage is verified skill coverage, not the probability of being hired.")

if st.button("Match selected jobs", type="primary", disabled=not selected_jobs):
    try:
        with st.spinner("Comparing standardized skill IDs and saving the ranking..."):
            output = match_selected_jobs(
                user_id=str(user_id), resume_extraction_run_id=selected_resume,
                job_extraction_run_ids=selected_jobs, save=True,
            )
        st.session_state["cc_exact_match_results"] = output
        st.session_state["cc_exact_match_signature"] = (selected_resume, tuple(selected_jobs))
    except Exception as exc:
        st.error(f"Job matching failed: {exc}")
        st.exception(exc)

result = st.session_state.get("cc_exact_match_results")
signature = st.session_state.get("cc_exact_match_signature")
if not result or signature != (selected_resume, tuple(selected_jobs)):
    st.info("Select jobs and click **Match selected jobs** to see rankings.")
    st.stop()

results = result["results"]
if not results:
    st.warning("The matching service returned no jobs. Select at least one saved job and try again.")
    st.stop()
st.divider()
st.subheader("3. Ranked job recommendations")
st.caption(
    "Coverage = distinct matched job skills / distinct extracted job skills. "
    "A job with fewer than five extracted skills is flagged as limited evidence."
)
if result.get("match_run_id"):
    st.caption(f"Saved comparison ID: {result['match_run_id']}")

ranking_table = pd.DataFrame([
    {
        "Rank": r["rank"] if r["rank"] is not None else "—",
        "Job": r["title"], "Company": r["company"],
        "Job Publisher": r.get("job_publisher") or "Unknown",
        "Skill coverage": r["coverage_percent"],
        "Matched": r["matched_count"], "Missing": r["missing_count"],
        "Job skills": r["total_job_skills"],
        "Required coverage": r["required_coverage"],
        "Evidence": "Limited" if r["evidence_warning"] else "Normal",
    }
    for r in results
])
st.dataframe(
    ranking_table, hide_index=True, use_container_width=True,
    column_config={
        "Skill coverage": st.column_config.ProgressColumn(
            "Skill coverage (%)", min_value=0, max_value=100, format="%.1f%%"
        ),
        "Required coverage": st.column_config.NumberColumn(
            "Required coverage (%)", format="%.1f%%"
        ),
    },
)

choice = st.selectbox(
    "Inspect matched and missing skills",
    options=range(len(results)),
    format_func=lambda i: (
        f"{results[i]['title']} — "
        f"{results[i]['coverage_percent'] if results[i]['coverage_percent'] is not None else 'N/A'}%"
    ),
)
chosen = results[choice]
if chosen["evidence_warning"]:
    st.warning("This posting has fewer than five extracted skills; its match rate may be misleading.")

m1, m2, m3 = st.columns(3)
m1.metric("Skill coverage", f"{chosen['coverage_percent']:.1f}%" if chosen["coverage_percent"] is not None else "N/A")
m2.metric("Matched", chosen["matched_count"])
m3.metric("Missing", chosen["missing_count"])

if chosen.get("source_url"):
    url = urlparse(chosen["source_url"])
    if url.scheme in {"http", "https"} and url.netloc:
        st.link_button("Open original job posting", chosen["source_url"])

matched_tab, missing_tab = st.tabs(["Matched skills", "Missing skills"])
for tab, status in [(matched_tab, "Matched"), (missing_tab, "Missing")]:
    with tab:
        rows = [d for d in chosen["details"] if d["status"] == status]
        if rows:
            st.dataframe(pd.DataFrame([{
                "Skill": d["skill_name"],
                "ESCO / Lightcast ID": d["library_key"],
                "Requirement": d["requirement_type"],
                "Job evidence": d["evidence"],
            } for d in rows]), hide_index=True, use_container_width=True)
        else:
            st.info(f"No {status.lower()} skills to display.")