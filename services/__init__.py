
import tempfile
from pathlib import Path

import pandas as pd
import streamlit as st

from extraction.pipeline import extract_resume_skills


st.set_page_config(
    page_title="Resume Extraction | Career Compass V2",
    layout="wide"
)

st.title("Resume Skill Extraction")
st.caption("N3 V2 — Exact, Verified Alias and Compact Matching")

uploaded_file = st.file_uploader(
    "Upload a resume",
    type=["docx", "pdf", "txt"]
)

show_audit = st.checkbox(
    "Include N-gram candidate audit",
    value=False
)

if uploaded_file is not None:

    st.write("File:", uploaded_file.name)

    if st.button("Extract Skills", type="primary"):

        try:
            suffix = Path(uploaded_file.name).suffix.lower()

            with tempfile.TemporaryDirectory() as temp_dir:

                resume_path = (
                    Path(temp_dir) / f"resume{suffix}"
                )

                resume_path.write_bytes(
                    uploaded_file.getvalue()
                )

                with st.spinner("Running N3 V2 extraction..."):
                    result = extract_resume_skills(
                        resume_path,
                        include_audit=show_audit
                    )

            st.session_state["extraction_result"] = result
            st.session_state["uploaded_resume_name"] = (
                uploaded_file.name
            )

        except Exception as error:
            st.error(f"Extraction failed: {error}")


if "extraction_result" in st.session_state:

    result = st.session_state["extraction_result"]
    skills = result["skills"]
    summary = result["summary"]

    st.success("N3 V2 extraction completed")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Unique Skills",
        summary["unique_skills"]
    )

    col2.metric(
        "Exact Detections",
        summary["exact_detections"]
    )

    col3.metric(
        "Processing Time",
        f'{summary["processing_ms"]} ms'
    )

    if skills:

        skill_df = pd.DataFrame([
            {
                "Skill ID": item["skill_id"],
                "Skill Name": item["skill_name"],
                "Source": item["source"],
                "Methods": item["methods"],
                "Matched Terms": item["matched_terms"],
                "Alias Quality": item["alias_qualities"],
                "Evidence Count": item["evidence_count"],
                "Review Required": item["review_required"]
            }
            for item in skills
        ])

        st.subheader("Extracted Skills")

        st.dataframe(
            skill_df,
            use_container_width=True,
            hide_index=True
        )

        st.download_button(
            "Download Extraction Results (CSV)",
            data=skill_df.to_csv(index=False),
            file_name="n3_v2_extracted_skills.csv",
            mime="text/csv"
        )

        with st.expander("View Extraction Evidence"):

            for skill in skills:

                st.markdown(
                    f"**{skill['skill_name']}**"
                )

                st.json(skill["evidence"])

    else:
        st.warning("No skills were extracted.")

    if show_audit and "ngram_audit" in result:

        st.subheader("N-gram Candidate Audit")

        st.dataframe(
            result["ngram_audit"],
            use_container_width=True
        )
