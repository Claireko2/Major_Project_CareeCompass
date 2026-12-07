import streamlit as st

from database.connection import test_connection


st.set_page_config(
    page_title="Career Compass V2",
    page_icon="🧭",
    layout="wide"
)

st.title("Career Compass V2")

st.caption(
    "Resume–Job Skill Matching Prototype"
)

st.subheader("Database Connection")

if st.button("Test PostgreSQL Connection"):

    try:

        database_name, schema_name, skill_count = (
            test_connection()
        )

        st.success(
            f"Connected to {database_name}"
        )

        st.write(
            "Schema:", schema_name
        )

        st.metric(
            "Skills in Database",
            skill_count
        )

    except Exception as error:

        st.error(
            f"Connection failed: {error}"
        )