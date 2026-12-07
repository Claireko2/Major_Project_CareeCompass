"""Local demo only; never expose this page in a real recruitment deployment."""
import os
import logging
from uuid import UUID
import pandas as pd
import streamlit as st
from sqlalchemy import create_engine, text
from services.candidate_repository import (list_jobs, list_candidates, get_job_skills, get_candidate_skills)
from services.candidate_matching import rank_candidates

st.title('Candidate Matching')
st.caption('Compare documented skills against one saved job. Not a hiring recommendation or automatic rejection tool.')
if os.getenv('CC_CANDIDATE_DEMO_ENABLED') != '1':
    st.info('Local synthetic demo is disabled.')
    st.stop()
try:
    owner = str(UUID(os.environ['CC_DEMO_OWNER_ID']))
    db_url = os.environ['CC_DEMO_DATABASE_URL']
except (KeyError, ValueError):
    st.error('Set CC_DEMO_OWNER_ID and CC_DEMO_DATABASE_URL on the server.')
    st.stop()

@st.cache_resource
def demo_engine(url):
    return create_engine(url, pool_pre_ping=True)


def pct(v):
    return 'N/A' if v is None else f'{v:.1f}%'

engine = demo_engine(db_url)
try:
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        jobs = list_jobs(conn)
        if not jobs:
            st.info('No active jobs with completed extraction runs. Extract a saved job first.')
            st.stop()
        job = st.selectbox('Select a job', jobs, format_func=lambda j: f"{j['title']} | {j['company'] or 'Unknown employer'} | {j['job_id'][:8]}")
        candidates = list_candidates(conn, owner, job['library_version_id'])
        job_skills = get_job_skills(conn, job['job_id'], job['job_run_id'])
except Exception:
    logging.exception('Candidate demo retrieval failed')
    st.error('Unable to retrieve demo data. Check server logs and database configuration.')
    st.stop()

st.caption(f"Job extraction: {job['algorithm_version']} | Run: {job['job_run_id']} | Library: {job['library_version_id']}")
if not job_skills:
    st.warning('No extracted job requirements. Coverage is N/A; no ranking is produced.')
    st.stop()
with st.expander('Job skill requirements', expanded=True):
    st.dataframe(pd.DataFrame(job_skills), hide_index=True, use_container_width=True)
if not candidates:
    st.info('No completed synthetic resume runs with the same library version. Extract the test resumes first.')
    st.stop()

# Widget values are opaque resume IDs from the scoped result, not arbitrary DB IDs.
by_id = {c['resume_id']: c for c in candidates}
chosen = st.multiselect('Select synthetic candidates', list(by_id), default=list(by_id),
                        format_func=lambda cid: f"{by_id[cid]['label']} ({cid[:8]})",
                        key=f"candidate_pool_{job['job_run_id']}")
if not st.button('Compare candidates', type='primary', disabled=not chosen):
    st.stop()
try:
    with engine.begin() as conn:
        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
        # Re-read scoped records and compare exact run IDs to avoid stale selections.
        current_jobs = {j['job_id']: j for j in list_jobs(conn)}
        if current_jobs.get(job['job_id'], {}).get('job_run_id') != job['job_run_id']:
            raise ValueError('Job extraction changed. Reload the page and retry.')
        current = {c['resume_id']: c for c in list_candidates(conn, owner, job['library_version_id'])}
        pool = []
        for cid in chosen:
            c = current.get(cid)
            if c is None or c['resume_run_id'] != by_id[cid]['resume_run_id']:
                raise ValueError('Candidate extraction changed. Reload the page and retry.')
            pool.append({**c, 'skills': get_candidate_skills(conn, owner, c, job['library_version_id'])})
        requirements = get_job_skills(conn, job['job_id'], job['job_run_id'])
        results = rank_candidates(pool, requirements)
except ValueError as exc:
    st.warning(str(exc))
    st.stop()
except Exception:
    logging.exception('Candidate comparison failed')
    st.error('Comparison failed. Check server logs.')
    st.stop()

st.subheader('Synthetic candidate skill comparison')
st.caption('Ordered by required coverage, then overall coverage. Equal scores share a rank. Missing extraction evidence is not proof of missing ability.')
if any(r['algorithm_version'] != job['algorithm_version'] for r in results):
    st.warning('Job and resume extraction algorithm versions differ. Review comparability before interpreting coverage.')
summary = pd.DataFrame([{'Rank': r['rank'], 'Candidate': r['label'],
    'Required coverage': pct(r['required_coverage']), 'Overall coverage': pct(r['overall_coverage']),
    'Preferred coverage': pct(r['preferred_coverage']),
    'Matched': f"{r['matched_count']}/{r['job_skill_count']}",
    'Resume skills': r['resume_skill_count'], 'Warnings': ' | '.join(r['warnings'])} for r in results])
st.dataframe(summary, hide_index=True, use_container_width=True)
for r in results:
    with st.expander(f"{r['label']} ({r['resume_id'][:8]}) — {pct(r['overall_coverage'])}"):
        st.caption(f"Resume run: {r['resume_run_id']} | Algorithm: {r['algorithm_version']}")
        for warning in r['warnings']:
            st.warning(warning)
        st.dataframe(pd.DataFrame(r['details']), hide_index=True, use_container_width=True)
st.caption('Read-only demo. No candidate records, decisions, shortlists or matching results are persisted.')
