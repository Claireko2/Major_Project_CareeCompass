"""Search JSearch, selectively import jobs through local FastAPI, and inspect saved skills.

Save as pages/3_Saved_Jobs.py in the Career_Compass_V2 project.
Uses existing services.jsearch, local FastAPI, and PostgreSQL connection.
"""

import hashlib
import os
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

from services.jsearch import fetch_jsearch_jobs

import pandas as pd
import streamlit as st

from services.storage import _connect


def job_identity(job: dict) -> tuple[str, str, str, str]:
    """Identity from the same attributes saved by Career Compass.

    JSearch sometimes changes external job IDs for identical listings, so the
    employer/title/description fingerprint is a useful secondary identifier.
    """
    description = str(job.get("description") or "").strip()
    digest = hashlib.sha256(description.encode("utf-8")).hexdigest() if description else ""
    title = str(job.get("title") or "").strip().lower()
    company = " ".join(str(job.get("company") or "").casefold().split())
    return (str(job.get("external_job_id") or ""), title, company, digest)


@st.cache_data(ttl=30, show_spinner=False)
def load_jobs(
    source: str,
    keyword: str,
    current_search: tuple[tuple[str, str, str, str], ...] | None = None,
) -> list[dict]:
    """Latest completed extraction per saved posting.

    General keyword mode searches title, company, publisher, location,
    description, and extracted canonical skill names. Current-search mode
    matches the exact API results via external ID OR a content fingerprint.
    These modes intentionally have distinct semantics.
    """
    pattern = f"%{keyword.strip()}%"
    matches = current_search or ()
    external_ids = [k[0] for k in matches if k[0]]
    titles = [k[1] for k in matches if k[3]]
    companies = [k[2] for k in matches if k[3]]
    digests = [k[3] for k in matches if k[3]]
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    jp.id::text AS job_id,
                    jp.external_job_id,
                    jp.title,
                    COALESCE(c.name, '') AS company,
                    COALESCE(c.normalized_name, '') AS company_key,
                    COALESCE(jp.location_text, '') AS location,
                    jp.source,
                    COALESCE(jp.job_publisher, '') AS job_publisher,
                    COALESCE(jp.source_url, '') AS source_url,
                    latest.run_id,
                    latest.content_sha256,
                    latest.description,
                    latest.completed_at,
                    latest.skill_count
                FROM public.job_postings AS jp
                LEFT JOIN public.companies AS c ON c.id = jp.company_id
                JOIN LATERAL (
                    SELECT
                        jer.id::text AS run_id,
                        jer.id AS run_uuid,
                        jdv.description,
                        jdv.content_sha256,
                        jer.completed_at,
                        (
                            SELECT COUNT(DISTINCT js.skill_id)
                            FROM public.job_skills AS js
                            WHERE js.job_extraction_run_id = jer.id
                        ) AS skill_count
                    FROM public.job_description_versions AS jdv
                    JOIN public.job_extraction_runs AS jer
                      ON jer.description_version_id = jdv.id
                    WHERE jdv.job_id = jp.id
                      AND jer.status = 'completed'
                    ORDER BY jer.created_at DESC, jer.id DESC
                    LIMIT 1
                ) AS latest ON TRUE
                WHERE (%s = 'All' OR jp.source = %s)
                  AND (
                      %s = '' OR jp.title ILIKE %s
                      OR c.name ILIKE %s
                      OR jp.job_publisher ILIKE %s
                      OR jp.location_text ILIKE %s
                      OR latest.description ILIKE %s
                      OR EXISTS (
                          SELECT 1
                          FROM public.job_skills AS js
                          JOIN public.skills AS skill ON skill.id = js.skill_id
                          WHERE js.job_extraction_run_id = latest.run_uuid
                            AND skill.name ILIKE %s
                      )
                  )
                  AND (
                      %s::boolean IS FALSE
                      OR (
                          jp.source = 'jsearch'
                          AND (
                              jp.external_job_id = ANY(%s::text[])
                              OR EXISTS (
                                  SELECT 1
                                  FROM unnest(
                                      %s::text[], %s::text[], %s::text[]
                                  ) AS incoming(title_key, company_key, digest)
                                  WHERE lower(btrim(jp.title)) = incoming.title_key
                                    AND COALESCE(c.normalized_name, '') = incoming.company_key
                                    AND latest.content_sha256 = incoming.digest
                              )
                          )
                      )
                  )
                ORDER BY latest.completed_at DESC NULLS LAST, jp.id DESC
                LIMIT 200
                """,
                (
                    source, source, keyword.strip(),
                    pattern, pattern, pattern, pattern, pattern, pattern,
                    bool(current_search is not None),
                    external_ids, titles, companies, digests,
                ),
            )
            return cur.fetchall()


@st.cache_data(ttl=30, show_spinner=False)
def load_skills(run_id: str) -> list[dict]:
    """Get skill names and library keys for the selected job extraction."""
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    s.library_key AS skill_id,
                    s.name AS skill_name,
                    COALESCE(s.source_label, '') AS source,
                    js.requirement_type,
                    COALESCE(js.evidence_text, '') AS evidence
                FROM public.job_skills AS js
                JOIN public.skills AS s ON s.id = js.skill_id
                WHERE js.job_extraction_run_id = %s::uuid
                ORDER BY
                    CASE js.requirement_type
                        WHEN 'required' THEN 1
                        WHEN 'preferred' THEN 2
                        ELSE 3
                    END,
                    s.name
                """,
                (run_id,),
            )
            return cur.fetchall()


@st.cache_data(ttl=30, show_spinner=False)
def load_ambiguous(run_id: str) -> list[dict]:
    """Only unresolved aliases: they intentionally have no assigned skill ID."""
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT alias_text, location, sentence
                FROM public.job_unresolved_aliases
                WHERE job_extraction_run_id = %s::uuid
                ORDER BY alias_text, location
                """,
                (run_id,),
            )
            return cur.fetchall()


def safe_http_url(value: str) -> bool:
    parsed = urlparse(value or '')
    return parsed.scheme in {'http', 'https'} and bool(parsed.netloc)


# ============================================================
# LIVE JSEARCH SEARCH + SELECTIVE IMPORT
# ============================================================
load_dotenv()


@st.cache_data(ttl=30, show_spinner=False)
def saved_jsearch_ids() -> set[str]:
    """Avoid extra extraction runs for jobs already in PostgreSQL."""
    with _connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT external_job_id FROM public.job_postings "
                "WHERE source = 'jsearch' AND external_job_id IS NOT NULL"
            )
            return {row['external_job_id'] for row in cur.fetchall()}


st.title('Job Search & Saved Postings')
st.caption('Search JSearch → preview jobs → import selected jobs → N3 V2 → PostgreSQL')

with st.expander('Search JSearch API', expanded=True):
    with st.form('jsearch_search_form'):
        col_a, col_b = st.columns([2, 2])
        with col_a:
            keywords = st.text_input('Job title or keywords', value='Data Scientist')
        with col_b:
            location = st.text_input('Location', value='Vancouver, BC')
        col_c, col_d = st.columns(2)
        with col_c:
            posted = st.selectbox(
                'Date posted', ['all', 'today', '3days', 'week', 'month'],
                index=0,
            )
        with col_d:
            pages = st.number_input('Pages (10 jobs per page)', min_value=1,
                                    max_value=3, value=1, step=1)
        searched = st.form_submit_button('Search jobs', type='primary')

    if searched:
        if not keywords.strip():
            st.warning('Enter job title or keywords.')
        else:
            query = f'{keywords.strip()} jobs in {location.strip()}' if location.strip() else keywords.strip()
            try:
                with st.spinner('Searching JSearch...'):
                    found = fetch_jsearch_jobs(
                        query=query, country='ca', num_pages=int(pages),
                        date_posted=posted,
                    )
                st.session_state['cc_jsearch_results'] = found
                st.session_state['cc_jsearch_query'] = query
                st.session_state.pop('cc_jsearch_import_report', None)
                # Clear selections from the previous search (if any).
                st.session_state.pop('cc_jsearch_selection', None)
            except Exception as exc:
                st.session_state['cc_jsearch_results'] = []
                st.error(f'JSearch search failed: {exc}')

    found_jobs = st.session_state.get('cc_jsearch_results', [])
    if found_jobs:
        st.success(f'{len(found_jobs)} jobs returned for: {st.session_state.get("cc_jsearch_query", "")}.')
        try:
            existing_ids = saved_jsearch_ids()
        except Exception as exc:
            st.error(f'Cannot check saved job IDs: {exc}')
            existing_ids = set()

        current_keys = tuple(job_identity(job) for job in found_jobs)
        try:
            saved_from_current = load_jobs('jsearch', '', current_keys)
        except Exception as exc:
            st.warning(f'Could not reconcile this search against saved jobs: {exc}')
            saved_from_current = []
        saved_content_keys = {
            (r['title'].strip().lower(), r['company_key'], r['content_sha256'])
            for r in saved_from_current
        }

        def current_status(job: dict) -> str:
            external_id, title_key, company_key, digest = job_identity(job)
            if external_id and external_id in existing_ids:
                return 'Saved (same JSearch ID)'
            if digest and (title_key, company_key, digest) in saved_content_keys:
                return 'Saved (same content, different ID)'
            return 'Not saved'

        st.dataframe(pd.DataFrame([
            {
                'Job title': j.get('title', ''),
                'Company': j.get('company') or '',
                'Job Publisher': j.get('job_publisher') or 'Unknown',
                'Location': j.get('location') or '',
                'Description chars': len(j.get('description') or ''),
                'Saved status': current_status(j),
            }
            for j in found_jobs
        ]), use_container_width=True, hide_index=True)

        preview_index = st.selectbox(
            'Preview job description', options=range(len(found_jobs)),
            format_func=lambda i: (
                f"{found_jobs[i].get('title', 'Untitled')} — "
                f"{found_jobs[i].get('company') or 'Unknown company'}"
            ),
            key='cc_jsearch_preview',
        )
        preview = found_jobs[preview_index]
        if safe_http_url(preview.get('source_url') or ''):
            st.link_button('View original job posting', preview['source_url'])
        with st.expander('Show full description'):
            st.text_area('Description preview', preview.get('description') or '',
                         height=240, disabled=True, key='cc_jsearch_description')

        selected_indices = st.multiselect(
            'Select jobs to extract and save',
            options=list(range(len(found_jobs))),
            format_func=lambda i: (
                f"{'[Saved] ' if current_status(found_jobs[i]) != 'Not saved' else ''}"
                f"{found_jobs[i].get('title', 'Untitled')} — "
                f"{found_jobs[i].get('company') or 'Unknown company'}"
            ),
            key='cc_jsearch_selection',
        )
        skip_saved = st.checkbox('Skip previously saved postings', value=True)
        if st.button('Extract & save selected jobs', type='primary',
                     disabled=not selected_indices):
            api_key = os.getenv('CC_API_KEY')
            api_url = os.getenv('CC_API_URL', 'http://127.0.0.1:8000').rstrip('/')
            if not api_key:
                st.error('CC_API_KEY is missing from your .env file.')
            else:
                progress = st.progress(0)
                report = []
                chosen = [found_jobs[i] for i in selected_indices]
                for i, job in enumerate(chosen, 1):
                    external_id = job.get('external_job_id')
                    label = job.get('title') or 'Untitled'
                    if skip_saved and current_status(job) != 'Not saved':
                        report.append({'Job': label, 'Result': 'Skipped (already saved)',
                                       'Skills': None, 'Details': current_status(job)})
                    else:
                        try:
                            response = requests.post(
                                f'{api_url}/api/jobs/extract',
                                headers={'X-API-Key': api_key},
                                json={**job, 'save': True}, timeout=120,
                            )
                            response.raise_for_status()
                            result = response.json()
                            if not result.get('saved'):
                                raise RuntimeError('API did not confirm database save')
                            save_result = result['saved']
                            if not isinstance(save_result, dict):
                                raise RuntimeError('Unexpected API saved payload')
                            was_skipped = bool(save_result.get('skipped'))
                            report.append({
                                'Job': label,
                                'Result': 'Skipped (duplicate)' if was_skipped else 'Saved',
                                'Skills': None if was_skipped else result.get('verified_skill_count'),
                                'Details': save_result.get('reason', '') if was_skipped else '',
                            })
                            if not was_skipped:
                                if external_id:
                                    existing_ids.add(external_id)
                                _, t, c, h = job_identity(job)
                                saved_content_keys.add((t, c, h))
                        except requests.RequestException as exc:
                            details = (exc.response.text[:350] if exc.response is not None
                                       else str(exc))
                            report.append({'Job': label, 'Result': 'Failed',
                                           'Skills': None, 'Details': details})
                        except Exception as exc:
                            report.append({'Job': label, 'Result': 'Failed',
                                           'Skills': None, 'Details': str(exc)})
                    progress.progress(i / len(chosen))
                st.session_state['cc_jsearch_import_report'] = report
                saved_jsearch_ids.clear()
                load_jobs.clear()
                load_skills.clear()
                load_ambiguous.clear()

    if st.session_state.get('cc_jsearch_import_report'):
        st.subheader('Import results')
        st.dataframe(pd.DataFrame(st.session_state['cc_jsearch_import_report']),
                     use_container_width=True, hide_index=True)
    elif searched and not found_jobs:
        st.info('No jobs found. Try other keywords, locations, or a broader date range.')

st.divider()
st.subheader('Jobs saved in PostgreSQL')

live_results = st.session_state.get('cc_jsearch_results', [])
if live_results:
    saved_mode = st.radio(
        'Saved job view',
        ['From latest JSearch search', 'Search all saved jobs'],
        horizontal=True,
    )
else:
    saved_mode = 'Search all saved jobs'

if saved_mode == 'Search all saved jobs':
    left, right = st.columns([1, 3])
    with left:
        source_filter = st.selectbox('Source', ['jsearch', 'manual', 'All'])
    with right:
        search = st.text_input(
            'Search saved jobs by title, company, description, or skill',
            placeholder='Machine Learning',
        )
    current_search = None
else:
    source_filter, search = 'jsearch', ''
    current_search = tuple(job_identity(job) for job in live_results)
    st.caption(
        f"Showing saved matches for the latest JSearch query: "
        f"{st.session_state.get('cc_jsearch_query', '')}. "
        "Includes matches by JSearch ID or identical employer/title/description."
    )

if st.button('Refresh saved jobs'):
    load_jobs.clear()
    saved_jsearch_ids.clear()
    load_skills.clear()
    load_ambiguous.clear()

try:
    jobs = load_jobs(source_filter, search, current_search)
except Exception as exc:
    st.error(f'Unable to load saved jobs: {exc}')
    st.stop()

if current_search is not None:
    st.caption(
        f"{len(live_results)} JSearch listing(s) returned; "
        f"{len(jobs)} matching saved unique job record(s). "
        "Counts may differ because of duplicate listings or unsaved/failed imports."
    )

if not jobs:
    st.info('No saved postings with completed extraction were found for this view. Check the import results or switch to Search all saved jobs.')
    st.stop()

st.metric('Jobs shown', len(jobs))

job_table = pd.DataFrame([
    {
        'Title': j['title'],
        'Company': j['company'],
        'Job Publisher': j.get('job_publisher') or 'Unknown',
        'Location': j['location'],
        'Source': j['source'],
        'Extracted skills': j['skill_count'],
        'Last extraction': j['completed_at'],
    }
    for j in jobs
])
st.dataframe(job_table, use_container_width=True, hide_index=True)

job_by_id = {j['job_id']: j for j in jobs}
selected_id = st.selectbox(
    'View job details',
    options=list(job_by_id),
    format_func=lambda job_id: (
        f"{job_by_id[job_id]['title']} — "
        f"{job_by_id[job_id]['company'] or 'Unknown company'}"
    ),
)
selected_job = job_by_id[selected_id]

if st.button("Match this job with my resume"):
    st.session_state["cc_match_selected_jobs"] = [
        selected_job["run_id"]
    ]

    st.switch_page("pages/4_Job_Matching.py")
try:
    skills = load_skills(selected_job['run_id'])
    ambiguous = load_ambiguous(selected_job['run_id'])
except Exception as exc:
    st.error(f'Unable to load skill details: {exc}')
    st.stop()

st.subheader(selected_job['title'])
st.write(f"**Company:** {selected_job['company'] or 'Unknown'}")
st.write(f"**Job Publisher:** {selected_job.get('job_publisher') or 'Unknown'}")
st.write(f"**Location:** {selected_job['location'] or 'Not provided'}")
if safe_http_url(selected_job['source_url']):
    st.link_button('Open job link', selected_job['source_url'])

c1, c2, c3 = st.columns(3)
c1.metric('Verified skills', len(skills))
c2.metric('Required skills', sum(s['requirement_type'] == 'required' for s in skills))
c3.metric('Ambiguous aliases', len(ambiguous))

skills_tab, ambiguous_tab, description_tab = st.tabs([
    'Extracted skills', 'Ambiguous aliases', 'Job description'
])

with skills_tab:
    if skills:
        skills_df = pd.DataFrame([
            {
                'Skill ID': s['skill_id'],
                'Skill Name': s['skill_name'],
                'Source': s['source'],
                'Requirement': s['requirement_type'],
                'Evidence': s['evidence'],
            }
            for s in skills
        ])
        st.dataframe(skills_df, use_container_width=True, hide_index=True)
    else:
        st.info('No verified skills saved for this extraction.')

with ambiguous_tab:
    if ambiguous:
        st.caption('These aliases are unassigned; they are not counted as verified skills.')
        st.dataframe(pd.DataFrame(ambiguous), use_container_width=True, hide_index=True)
    else:
        st.info('No ambiguous aliases saved for this job.')

with description_tab:
    st.text_area('Saved original description', selected_job['description'], height=360, disabled=True)
