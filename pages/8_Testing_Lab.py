"""Career Compass V2 — local, read-only skill extraction Testing Lab."""
from pathlib import Path
import json
import sys
import pandas as pd
import streamlit as st
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / '.env')

from benchmarks.dataset import list_versions, load_suite
from benchmarks.registry import REGISTRY
from benchmarks.runner import run_benchmarks, summary_rows

SESSION = 'cc_testing_lab_report'
st.title('Testing Lab')
st.caption('Universal benchmarks · interchangeable extractors · local regression evaluation')
st.info('Development use only. No resume/job records are saved. Draft targets need human review before formal accuracy claims.')

versions = list_versions()
if not versions:
    st.error('No benchmark datasets found under benchmarks/datasets/.')
    st.stop()

version = st.selectbox('Benchmark dataset version', versions, index=len(versions)-1)
try:
    documents = load_suite(version)
except Exception as exc:
    st.error(f'Cannot load dataset: {exc}')
    st.stop()

suite = st.radio('Document type', ['Both','Resume','Job posting'], horizontal=True)
kinds = {'Both':('resume','job'), 'Resume':('resume',), 'Job posting':('job',)}[suite]
selected = st.multiselect('Extraction algorithms', options=list(REGISTRY), default=list(REGISTRY))
col1,col2 = st.columns(2)
with col1:
    repetitions = st.number_input('Repetitions per document', min_value=1,max_value=10,value=1,step=1)
with col2:
    library_version = st.text_input('Skill library version (optional)', help='Enter the actual version you have loaded. This records it; it does not switch the matcher cache.')
st.caption('N3 runs with the current checkout and matcher configuration. Filter and threshold switches are intentionally absent until the underlying pipeline exposes verified configuration options.')

with st.expander('Preview fixtures and draft ground truth'):
    for doc in documents:
        if doc.kind not in kinds:
            continue
        st.markdown(f'**{doc.id}** — {doc.annotations.get("status", "draft")}')
        st.code('\n'.join(f'{i:03d}  {line}' for i,line in enumerate(doc.text.splitlines(),1)),language='text')
        st.dataframe(pd.DataFrame(doc.annotations['lines']), hide_index=True,use_container_width=True)

if st.button('Run benchmark',type='primary',disabled=not selected):
    st.session_state.pop(SESSION,None)
    progress = st.progress(0,text='Preparing extractors…')
    def on_progress(done,total,message):
        progress.progress(done/total,text=message)
    try:
        st.session_state[SESSION] = run_benchmarks(version,selected,kinds,int(repetitions),library_version,on_progress)
    except Exception as exc:
        st.error(f'Benchmark failed: {exc}')
        st.stop()
    progress.progress(1.0,text='Benchmark finished. Review results and any errors.')

report = st.session_state.get(SESSION)
if not report:
    st.stop()
st.divider()
st.subheader('Latest completed benchmark run')
st.caption(f"Run {report['run_id']} · Dataset {report['dataset_version']} · Recorded library: {report['library_version_user_supplied']}")
st.caption('Results refer to the recorded run, not any changes to the selectors above.')
if report['errors']:
    st.warning(f"{len(report['errors'])} execution errors; failed runs are not counted as zero-score tests.")
    st.dataframe(pd.DataFrame(report['errors']),hide_index=True,use_container_width=True)

st.download_button('Download full benchmark JSON',json.dumps(report,indent=2,ensure_ascii=False,default=str),
                   file_name=f"benchmark_{report['run_id']}.json",mime='application/json')
if not report['runs']:
    st.error('No successful runs. Check the initialization/extraction errors above.')
    st.stop()

# Select one actual execution; do not pool different documents or repetitions.
st.subheader('Skill extraction scores')
idx = st.selectbox('Algorithm / document / repetition',range(len(report['runs'])),
                   format_func=lambda i: f"{report['runs'][i]['algorithm']} | {report['runs'][i]['document_id']} | run {report['runs'][i]['repeat']}",
                   key='cc_testing_lab_metrics_run')
run = report['runs'][idx]
score = run['summary']


def format_percent(value):
    return 'N/A' if value is None or pd.isna(value) else f'{value:.2%}'


p_col, r_col, f_col, fpr_col = st.columns(4)
p_col.metric('Precision', format_percent(score['closed_world_precision']))
r_col.metric('Recall', format_percent(score['closed_world_recall']))
f_col.metric('F1-score', format_percent(score['closed_world_f1']))
fpr_col.metric('FPR (excluded lines)', format_percent(score.get('negative_line_fpr')))
st.caption('Precision, recall and F1 use exhaustive/excluded annotation lines. FPR uses only explicitly excluded lines: lines with ≥1 accepted skill / all excluded lines. Lower FPR is better; its unit differs from the other scores.')
if 'negative_line_fpr' not in score:
    st.info('This report predates the FPR update. Run the benchmark again.')
else:
    st.caption(f"Negative controls: {score.get('negative_line_fp') if score.get('negative_line_fp') is not None else 'N/A'} false-positive lines / {score.get('negative_line_total')} excluded lines; true-negative lines: {score.get('negative_line_tn') if score.get('negative_line_tn') is not None else 'N/A'}.")
st.caption('N/A means not evaluable (including no excluded lines or missing evidence locations), not zero.')
if score.get('annotation_status') != 'reviewed':
    st.warning('Draft / unverified ground truth: scores are preliminary, not validated accuracy claims.')
if not score['line_metrics_valid']:
    st.warning('Line-level scores are unavailable because one or more detections lack verified annotated locations.')

c1, c2, c3, c4 = st.columns(4)
c1.metric('Target recall (all annotated lines)', format_percent(score['target_recall']))
c2.metric('Extras requiring review', score['extras_to_review'])
c3.metric('Extraction time', f"{run['seconds']:.3f} s")
c4.metric('False discovery rate', format_percent(score.get('closed_world_fdr')), help='FP / (TP + FP) on closed-world skill-line predictions; equivalent to 1 − precision. Not FPR.')

# Fair comparison: same document and repetition for each selected algorithm.
comparison = pd.DataFrame([
    {'Algorithm': r['algorithm'],
     'Precision': r['summary']['closed_world_precision'],
     'Recall': r['summary']['closed_world_recall'],
     'F1-score': r['summary']['closed_world_f1'],
     'FPR (excluded lines)': r['summary'].get('negative_line_fpr'),
     'FDR': r['summary'].get('closed_world_fdr')}
    for r in report['runs']
    if r['document_id'] == run['document_id'] and r['repeat'] == run['repeat']
]).set_index('Algorithm')
comparison = comparison.apply(pd.to_numeric, errors='coerce') * 100
st.markdown('**Algorithm comparison — same document and repetition**')
st.caption('Higher precision, recall and F1 are better; lower FPR and FDR are better. FPR is measured on negative lines, not individual skill identities.')
if comparison.notna().any().any():
    st.bar_chart(comparison, stack=False, y_label='Score (%)')
else:
    st.info('No evaluable closed-world scores for this document and repetition.')
st.dataframe(comparison.reset_index(), hide_index=True, use_container_width=True,
    column_config={c: st.column_config.NumberColumn(c + ' (%)', format='%.2f%%') for c in comparison.columns})

st.subheader('Full benchmark summary')
summary = pd.DataFrame(summary_rows(report))
metrics = ['target_recall','closed_world_precision','closed_world_recall','closed_world_f1','negative_line_fpr','closed_world_fdr']
for metric in metrics:
    summary[metric] = pd.to_numeric(summary.get(metric, pd.Series(float('nan'), index=summary.index)), errors='coerce') * 100
st.caption('Target recall = annotated targets found. Closed-world precision/recall/F1 apply only to lines marked exhaustive or excluded. Unreviewed extras are not false positives. FPR = violated excluded lines / all excluded lines; FDR = 1 − precision. Blank metrics = not evaluable. All starter annotations are draft.')
st.dataframe(summary,hide_index=True,use_container_width=True,column_config={
    c:st.column_config.NumberColumn(c.replace('_',' ').title()+' (%)',format='%.2f%%') for c in metrics
})
st.download_button('Download summary CSV (percentages)',summary.to_csv(index=False).encode('utf-8-sig'),
                   file_name='benchmark_summary.csv',mime='text/csv')

# Each row is a separate repetition. Runtime summary uses median, not best run.
med = summary.groupby(['algorithm','document'],as_index=False)['seconds'].median().rename(columns={'seconds':'median_seconds'})
st.markdown('**Median extraction runtime by document**')
st.dataframe(med,hide_index=True,use_container_width=True)
with st.expander('Recorded algorithm configuration and initialization times'):
    st.json(json.loads(json.dumps(report['algorithms'],default=str)))

st.subheader('Detailed results for selected run')
st.caption(f"{run['algorithm']} | {run['document_id']} | repetition {run['repeat']}")
if not run['summary']['line_metrics_valid']:
    st.warning('Some detections lack a verified annotated line. Line-level metrics are withheld; inspect the unlocated evidence.')
tabs = st.tabs(['Targets and errors','Section / occupation','Exclusion checks','Raw evidence','Ambiguous','Unlocated'])
with tabs[0]:
    detail = pd.DataFrame(run['details'])
    if not detail.empty:
        st.dataframe(detail,hide_index=True,use_container_width=True)
        st.download_button('Download selected run details CSV',detail.to_csv(index=False).encode('utf-8-sig'),file_name='benchmark_details.csv',mime='text/csv')
    else:
        st.info('No scored details.')
with tabs[1]:
    detail = pd.DataFrame(run['details'])
    if not detail.empty:
        for dimension in ('section','occupation'):
            st.markdown(f'**{dimension.title()}**')
            st.dataframe(detail.groupby([dimension,'status'],dropna=False).size().unstack(fill_value=0),use_container_width=True)
    else:
        st.info('No grouped results.')
for tab,key in zip(tabs[2:],['checks','raw_detections','ambiguous','unlocated']):
    with tab:
        data = run[key]
        if data:
            st.dataframe(pd.DataFrame(data),hide_index=True,use_container_width=True)
        else:
            st.info('No records.')
