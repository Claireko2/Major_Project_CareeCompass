"""Streamlit page to submit job descriptions to the authenticated local FastAPI."""
import json
import os
import urllib.error
import urllib.request

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

load_dotenv()
st.title("Job Posting — Extract Skills")
st.caption("Uses the same N3 V2 PostgreSQL matcher as resume extraction.")
st.info("Paste the job description text. This page does not scrape job-board URLs.")

with st.form("job_posting_form"):
    title = st.text_input("Job title")
    company = st.text_input("Company")
    location = st.text_input("Location")
    source_url = st.text_input("Source URL (optional metadata only)")
    description = st.text_area("Job description", height=300)
    save = st.checkbox("Save job and extracted skills to PostgreSQL", value=True)
    submit = st.form_submit_button("Extract Job Skills", type="primary")

if submit:
    if not title.strip() or not description.strip():
        st.error("Title and description are required")
        st.stop()
    api_key = os.getenv("CC_API_KEY")
    if not api_key:
        st.error("CC_API_KEY is missing from your project .env")
        st.stop()
    api_base = os.getenv("CC_API_URL", "http://127.0.0.1:8000")
    payload = {
        "title": title, "description": description,
        "company": company or None, "location": location or None,
        "source_url": source_url or None, "source": "manual", "save": save,
    }
    req = urllib.request.Request(
        api_base.rstrip("/") + "/api/jobs/extract",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "X-API-Key": api_key},
        method="POST",
    )
    try:
        with st.spinner("Extracting job skills..."):
            with urllib.request.urlopen(req, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        st.session_state["cc_job_result"] = result
    except urllib.error.HTTPError as error:
        st.error(f"API error {error.code}: {error.read().decode('utf-8')}")
    except urllib.error.URLError as error:
        st.error(f"Cannot reach the API: {error}. Is uvicorn running?")

result = st.session_state.get("cc_job_result")
if result:
    c1, c2 = st.columns(2)
    c1.metric("Verified job skills", result["verified_skill_count"])
    c2.metric("Ambiguous detections", result["ambiguous_detection_count"])
    rows = [
        {"Skill ID": s.get("skill_id"), "Skill Name": s.get("skill_name"),
         "Requirement": s.get("requirement_type"), "Methods": s.get("methods"),
         "Matched Terms": s.get("matched_terms"), "Evidence Count": s.get("evidence_count")}
        for s in result.get("skills", [])
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    if result.get("ambiguous"):
        with st.expander("Ambiguous aliases (no skill ID assigned)"):
            st.dataframe(pd.DataFrame(result["ambiguous"]), use_container_width=True)
    if result.get("saved"):
        st.success("Job, description version, and skill extraction saved to PostgreSQL")
        st.json(result["saved"])
