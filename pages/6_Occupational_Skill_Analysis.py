"""Career Compass V2 — Page 6: Occupational skill demand and missing requirements.

Requirement 1: Identify frequently requested skills in an occupational field
               and compare them with a saved resume.
Requirement 2: Highlight frequently requested skills not identified in that resume.

Read-only: uses saved N3 V2 extraction results in PostgreSQL. No ML or new API.
"""
from __future__ import annotations

import os
import uuid

import altair as alt
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from services.occupational_skills import (
    ROLE_TERMS,
    compare_top_skills,
    list_saved_resumes,
    load_field_jobs,
    load_job_skill_rows,
    load_resume_skill_ids,
    summarize_demand,
)

load_dotenv()


@st.cache_data(ttl=90, show_spinner=False)
def cached_jobs(field: str, custom: str, source: str, location: str) -> dict:
    return load_field_jobs(field, custom, source, location)


@st.cache_data(ttl=90, show_spinner=False)
def cached_skills(run_ids: tuple[str, ...]) -> list[dict]:
    return load_job_skill_rows(list(run_ids))


@st.cache_data(ttl=90, show_spinner=False)
def cached_resumes(user_id: str) -> list[dict]:
    return list_saved_resumes(user_id)


@st.cache_data(ttl=90, show_spinner=False)
def cached_resume_ids(run_id: str, user_id: str) -> set[str]:
    return load_resume_skill_ids(run_id, user_id)


def export_csv(frame: pd.DataFrame) -> bytes:
    """Excel-compatible CSV, neutralizing formula-like user-provided cells."""
    safe = frame.copy()
    for column in safe.columns:
        if safe[column].dtype == object:
            safe[column] = safe[column].map(
                lambda value: "'" + value
                if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                else value
            )
    return safe.to_csv(index=False).encode("utf-8-sig")


def comparison_frame(rows: list[dict]) -> pd.DataFrame:
    """Present both job demand and exact resume match status."""
    return pd.DataFrame([{
        "Skill": row["skill_name"],
        "ESCO / Lightcast ID": row["library_key"],
        "Jobs requesting": row["job_count"],
        "Demand %": row["demand_percent"],
        "Required (jobs)": row["required_job_count"],
        "Preferred (jobs)": row["preferred_job_count"],
        "In resume": "Yes" if row["in_resume"] else "No",
        "Resume status": "Documented" if row["in_resume"] else "NOT IDENTIFIED",
    } for row in rows])


st.title("Occupational Skill Demand & Missing Requirements")
st.caption("Career Compass V2 · Saved JSearch jobs · N3 V2 exact skills · PostgreSQL")
st.write(
    "**Requirement 1:** Find skills most frequently requested in an occupational "
    "field and compare them with a saved resume.  "
    "\n**Requirement 2:** Highlight high-demand skills that were **not identified "
    "in the selected resume**."
)

# Do not expose other users' resumes: scoped via the verified owner ID.
user_text = st.session_state.get("auth_user_id") or os.getenv("CC_DEV_USER_ID")
if not user_text:
    st.error("Sign in or set CC_DEV_USER_ID in .env for local testing.")
    st.stop()
try:
    user_id = str(uuid.UUID(str(user_text)))
except (ValueError, TypeError):
    st.error("Invalid user UUID in the session or CC_DEV_USER_ID.")
    st.stop()

try:
    resumes = cached_resumes(user_id)
except Exception as exc:
    st.error(f"Unable to load saved resumes: {exc}")
    st.stop()
if not resumes:
    st.info("Please upload, extract, and save a resume first.")
    st.stop()

st.subheader("Choose an occupational field and a saved resume")
left, right = st.columns(2)
with left:
    field = st.selectbox(
        "Occupational field (based on job titles)",
        [*ROLE_TERMS.keys(), "Custom title keyword"],
    )
    custom = (
        st.text_input("Custom job-title keyword", value="Data Scientist")
        if field == "Custom title keyword" else ""
    )
    source = st.selectbox("Saved job source", ["jsearch", "All"])
    location = st.text_input("Filter saved-job location (optional)", placeholder="Vancouver")

by_run = {row["run_id"]: row for row in resumes}
resume_keys = list(by_run)
preferred_run = st.session_state.get("occupation_resume_id")
with right:
    selected_run_id = st.selectbox(
        "Saved resume",
        resume_keys,
        index=resume_keys.index(preferred_run) if preferred_run in by_run else 0,
        format_func=lambda rid: f"{by_run[rid]['filename']} · {by_run[rid]['skill_count']} skills",
    )
    min_skills = st.select_slider(
        "Minimum verified skills per job",
        options=[0, 1, 3, 5, 10],
        value=3,
        help="Exclude job postings with very little skill evidence. This affects the sample denominator.",
    )
    min_demand = st.slider(
        "Frequently requested = at least this percentage of jobs",
        min_value=0, max_value=100, value=30, step=5,
        help="A 30% threshold means a skill appears in at least 30% of the selected saved postings.",
    )
    top_n = st.slider(
        "Number of skills to display in the comparison",
        min_value=5, max_value=50, value=20, step=5,
    )

if st.button("Refresh analysis from PostgreSQL"):
    cached_jobs.clear()
    cached_skills.clear()
    cached_resumes.clear()
    cached_resume_ids.clear()
    st.rerun()

try:
    with st.spinner("Loading saved job and resume skills..."):
        scope = cached_jobs(field, custom, source, location)
        available_jobs = scope["jobs"]
        jobs = [j for j in available_jobs if int(j["skill_count"]) >= min_skills]
        resume_ids = cached_resume_ids(selected_run_id, user_id)
        job_skill_rows = cached_skills(tuple(j["run_id"] for j in jobs))
        demand = summarize_demand(jobs, job_skill_rows, resume_ids)
except Exception as exc:
    st.error(f"Unable to analyze occupational skills: {exc}")
    st.stop()

st.subheader("Occupational demand snapshot")
col1, col2, col3 = st.columns(3)
col1.metric("Included job postings", len(jobs))
col2.metric("Verified resume skills", len(resume_ids))
col3.metric("Distinct job skills", len(demand))
st.caption(
    "Counts come only from saved postings matching the selected job-title field, "
    f"source and location (jobs with fewer than {min_skills} verified skills are excluded). "
    "They are not population-wide labour-market statistics."
)

if scope["truncated"]:
    st.warning("More than 2,000 jobs matched. Only the newest 2,000 are included.")
if len(jobs) < 10:
    st.warning("Small sample: fewer than 10 eligible postings; percentages may be unstable.")
if not jobs:
    st.info("No saved, successfully extracted jobs meet these filters. Import jobs or broaden the filters.")
    st.stop()

mismatched_versions = sum(
    j["library_version_id"] != by_run[selected_run_id]["library_version_id"]
    for j in jobs
)
if mismatched_versions:
    st.warning(
        f"{mismatched_versions} job extraction(s) use a different skill-library version "
        "from the resume. Exact UUID matching may undercount equivalent skills."
    )

# All qualifying frequently requested skills. "Top N" is ONLY a display limit.
frequent_skills = [r for r in demand if r["demand_percent"] >= min_demand]
displayed_skills = frequent_skills[:top_n]
# Requirement 2 is intentionally based on ALL frequent skills, not only the top-N table.
missing_frequent = [r for r in frequent_skills if not r["in_resume"]]
frequent_summary = compare_top_skills(frequent_skills)

# =============================================================
# REQUIREMENT 1 — OCCUPATIONAL FREQUENCY + RESUME COMPARISON
# =============================================================
st.subheader("1. Frequently requested skills vs. resume")
st.write(
    f"Across **{len(jobs)} included postings**, **{len(frequent_skills)}** distinct skills "
    f"appear in at least **{min_demand}%** of postings. The table displays up to "
    f"**{top_n}** of those skills, ordered by posting frequency."
)
if not frequent_skills:
    st.info("No skill meets this demand threshold. Try lowering the percentage.")
else:
    metric1, metric2, metric3 = st.columns(3)
    metric1.metric("Frequent skills documented", f"{frequent_summary['covered']} / {frequent_summary['top_count']}")
    metric2.metric("Frequent skills not identified", frequent_summary["missing"])
    metric3.metric("Frequent-skill coverage", f"{frequent_summary['top_coverage_percent']}%")
    st.caption(
        f"Posting-frequency-weighted coverage: {frequent_summary['weighted_coverage_percent']}%. "
        "This is extracted-skill coverage, not job suitability or hiring probability."
    )
    comparison = comparison_frame(displayed_skills)
    st.dataframe(comparison, use_container_width=True, hide_index=True)
    st.download_button(
        "Download full frequent-skill comparison (CSV)",
        export_csv(comparison_frame(frequent_skills)),
        file_name="frequent_occupational_skills_vs_resume.csv",
        mime="text/csv",
    )

# =============================================================
# REQUIREMENT 2 — HIGHLIGHT MISSING FREQUENT REQUIREMENTS
# =============================================================
st.subheader("2. Frequently requested requirements missing from the resume")
st.caption(
    "Here, 'requirements' means verified skills extracted from saved job postings, "
    "not education, years of experience, certifications, or other qualifications."
)
if not frequent_skills:
    st.info("No frequent requirements to compare at the selected threshold.")
elif not missing_frequent:
    st.success("All skills meeting the chosen demand threshold were identified in the selected resume.")
else:
    st.warning(
        f"{len(missing_frequent)} high-demand skill(s) were **not identified** in this resume's "
        "saved extraction. Review these first; this does not prove the candidate lacks them."
    )
    missing_frame = comparison_frame(missing_frequent)[[
        "Skill", "ESCO / Lightcast ID", "Jobs requesting", "Demand %",
        "Required (jobs)", "Preferred (jobs)", "Resume status",
    ]]
    # Show the highest-demand missing requirements first in both table and chart.
    missing_frame = missing_frame.sort_values(
        by=["Demand %", "Jobs requesting", "Skill"],
        ascending=[False, False, True],
        kind="stable",
    ).reset_index(drop=True)

    st.dataframe(missing_frame, use_container_width=True, hide_index=True)
    st.download_button(
        "Download missing frequent requirements (CSV)",
        export_csv(missing_frame),
        file_name="frequently_requested_missing_skills.csv",
        mime="text/csv",
    )

    st.markdown("**Most frequent missing requirements — highest demand first**")
    chart_rows = missing_frame.head(15)
    chart = (
        alt.Chart(chart_rows)
        .mark_bar()
        .encode(
            x=alt.X("Demand %:Q", title="Demand rate (%)", scale=alt.Scale(domain=[0, 100])),
            y=alt.Y("Skill:N", sort="-x", title=None),
            tooltip=[
                alt.Tooltip("Skill:N", title="Skill"),
                alt.Tooltip("Demand %:Q", title="Demand (%)", format=".1f"),
                alt.Tooltip("Jobs requesting:Q", title="Jobs requesting"),
            ],
        )
        .properties(height=max(240, 28 * len(chart_rows)))
    )
    st.altair_chart(chart, use_container_width=True)

    # Explainability: show which actual saved postings requested a missing skill.
    by_skill_id = {r["skill_id"]: r for r in missing_frequent}
    chosen_skill_id = st.selectbox(
        "Inspect jobs requesting a missing skill",
        list(by_skill_id),
        format_func=lambda sid: (
            f"{by_skill_id[sid]['skill_name']} "
            f"({by_skill_id[sid]['job_count']}/{len(jobs)} jobs)"
        ),
    )
    jobs_by_run = {str(j["run_id"]): j for j in jobs}
    proof = []
    seen_run_ids = set()
    for item in job_skill_rows:
        run_id = str(item["run_id"])
        if str(item["skill_id"]) != chosen_skill_id or run_id in seen_run_ids:
            continue
        job = jobs_by_run.get(run_id)
        if job is None:
            continue
        seen_run_ids.add(run_id)
        classification = (
            "Required" if item.get("is_required") else
            "Preferred" if item.get("is_preferred") else "Unspecified"
        )
        proof.append({
            "Job title": job["title"],
            "Company": job["company"],
            "Location": job["location"],
            "Requirement type": classification,
        })
    st.dataframe(pd.DataFrame(proof), use_container_width=True, hide_index=True)

with st.expander("Which saved job postings were included?"):
    st.dataframe(pd.DataFrame([{
        "Title": j["title"],
        "Company": j["company"],
        "Location": j["location"],
        "Source": j["source"],
        "Verified skills": j["skill_count"],
        "Extraction time": j["extracted_at"],
    } for j in jobs]), use_container_width=True, hide_index=True)

st.info(
    "Method: use the latest completed extraction per active saved posting; count each "
    "standardized skill UUID once per job. Demand % = jobs requesting the skill ÷ "
    "all eligible postings × 100. A missing requirement means N3 V2 did not "
    "identify that skill in the selected resume—not necessarily that the candidate lacks it. "
    "Job-title grouping is a heuristic, not an official occupational classification. "
    "Ambiguous aliases are excluded from confirmed matches."
)
