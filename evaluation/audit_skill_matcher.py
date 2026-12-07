"""Read-only audit for the frozen Career Compass V2.5 matcher. Run from project root.
Outputs are diagnostic, not semantic ground truth. No SQL/cache writes.
"""
from __future__ import annotations
import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict, Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Actual uploaded resume SKILLS lists, Laura's archived Section Audit,
# 52 localization diagnostic terms, and known regression/error probes.
SEED_GROUPS = [
    ('Cybersecurity Analyst_Samir Khan', 'SKILLS', 'SIEM, Microsoft Sentinel, Splunk, network security, TCP/IP, firewalls, vulnerability management, incident response, phishing analysis, endpoint security, Active Directory, Linux, Python, PowerShell, security documentation', ['SIEM', 'Microsoft Sentinel', 'Splunk', 'network security', 'TCP/IP', 'firewalls', 'vulnerability management', 'incident response', 'phishing analysis', 'endpoint security', 'Active Directory', 'Linux', 'Python', 'PowerShell', 'security documentation']),
    ('Data Analyst_Maya Chen', 'SKILLS', 'SQL, Python, pandas, NumPy, Excel, Power Query, Power BI, Tableau, PostgreSQL, SQL Server, statistics, data cleaning, A/B testing, KPI analysis, data visualization', ['SQL', 'Python', 'pandas', 'NumPy', 'Excel', 'Power Query', 'Power BI', 'Tableau', 'PostgreSQL', 'SQL Server', 'statistics', 'data cleaning', 'A/B testing', 'KPI analysis', 'data visualization']),
    ('Data Engineer _Priya Nair', 'SKILLS', 'Python, SQL, PySpark, Apache Spark, Airflow, Snowflake, AWS S3, AWS Glue, PostgreSQL, ETL, ELT, data warehousing, dimensional modeling, data quality, Git, Docker', ['Python', 'SQL', 'PySpark', 'Apache Spark', 'Airflow', 'Snowflake', 'AWS S3', 'AWS Glue', 'PostgreSQL', 'ETL', 'ELT', 'data warehousing', 'dimensional modeling', 'data quality', 'Git', 'Docker']),
    ('Data Scientist_Daniel Patel', 'SKILLS', 'Python, scikit-learn, pandas, NumPy, SciPy, SQL, statistics, probability, regression, classification, random forests, gradient boosting, feature engineering, model validation, A/B testing, Jupyter, Git', ['Python', 'scikit-learn', 'pandas', 'NumPy', 'SciPy', 'SQL', 'statistics', 'probability', 'regression', 'classification', 'random forests', 'gradient boosting', 'feature engineering', 'model validation', 'A/B testing', 'Jupyter', 'Git']),
    ('Executive Chef_Marco Rossi', 'SKILLS', 'Menu development, food preparation, food costing, inventory management, purchasing, kitchen operations, staff scheduling, leadership, HACCP, food safety, quality control, vendor management, recipe development', ['Menu development', 'food preparation', 'food costing', 'inventory management', 'purchasing', 'kitchen operations', 'staff scheduling', 'leadership', 'HACCP', 'food safety', 'quality control', 'vendor management', 'recipe development']),
    ('Financial Analyst_Michael Thompson', 'SKILLS', 'Financial analysis, budgeting, forecasting, variance analysis, financial modeling, Excel, Power Query, Power BI, SQL, reporting, scenario analysis, accounting principles, presentation, stakeholder communication', ['Financial analysis', 'budgeting', 'forecasting', 'variance analysis', 'financial modeling', 'Excel', 'Power Query', 'Power BI', 'SQL', 'reporting', 'scenario analysis', 'accounting principles', 'presentation', 'stakeholder communication']),
    ('Human Resources Specialist_Emily Rodriguez', 'SKILLS', 'Recruitment, employee relations, onboarding, HRIS, workforce analytics, Excel, Power Query, reporting, performance management, training coordination, employment documentation, conflict resolution, communication, confidentiality', ['Recruitment', 'employee relations', 'onboarding', 'HRIS', 'workforce analytics', 'Excel', 'Power Query', 'reporting', 'performance management', 'training coordination', 'employment documentation', 'conflict resolution', 'communication', 'confidentiality']),
    ('Industrial Electrician_Robert Wilson', 'SKILLS', 'Industrial electrical systems, PLCs, motor controls, VFDs, electrical troubleshooting, instrumentation, control panels, wiring, conduit, electrical schematics, preventive maintenance, commissioning, lockout/tagout, workplace safety', ['Industrial electrical systems', 'PLCs', 'motor controls', 'VFDs', 'electrical troubleshooting', 'instrumentation', 'control panels', 'wiring', 'conduit', 'electrical schematics', 'preventive maintenance', 'commissioning', 'lockout/tagout', 'workplace safety']),
    ('Machine Learning Engineer_Alex Morgan', 'SKILLS', 'Python, PyTorch, scikit-learn, TensorFlow, FastAPI, REST APIs, Docker, Kubernetes, GitHub Actions, AWS, PostgreSQL, MLflow, NLP, transformers, model deployment, monitoring, CI/CD', ['Python', 'PyTorch', 'scikit-learn', 'TensorFlow', 'FastAPI', 'REST APIs', 'Docker', 'Kubernetes', 'GitHub Actions', 'AWS', 'PostgreSQL', 'MLflow', 'NLP', 'transformers', 'model deployment', 'monitoring', 'CI/CD']),
    ('Marketing Specialist_Sofia Martinez', 'SKILLS', 'Digital marketing, SEO, SEM, Google Analytics, email marketing, social media, campaign analytics, Excel, market research, customer segmentation, content planning, CRM, reporting, presentation', ['Digital marketing', 'SEO', 'SEM', 'Google Analytics', 'email marketing', 'social media', 'campaign analytics', 'Excel', 'market research', 'customer segmentation', 'content planning', 'CRM', 'reporting', 'presentation']),
    ('Software Engineer_Jordan Lee', 'SKILLS', 'TypeScript, JavaScript, Node.js, Express, React, HTML, CSS, REST APIs, PostgreSQL, MySQL, Prisma, Git, Jest, Docker, Agile, software design, debugging', ['TypeScript', 'JavaScript', 'Node.js', 'Express', 'React', 'HTML', 'CSS', 'REST APIs', 'PostgreSQL', 'MySQL', 'Prisma', 'Git', 'Jest', 'Docker', 'Agile', 'software design', 'debugging']),
    ('Mechanical Engineer_Laura Kim (archived)', 'SKILLS', 'SolidWorks, AutoCAD, CAD, mechanical design, manufacturing, root-cause analysis, reliability, preventive maintenance, process improvement, statistical analysis, technical drawings, GD&T, Excel, project coordination', ['SolidWorks', 'AutoCAD', 'CAD', 'mechanical design', 'manufacturing', 'root-cause analysis', 'reliability', 'preventive maintenance', 'process improvement', 'statistical analysis', 'technical drawings', 'GD&T', 'Excel', 'project coordination']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Artificial Intelligence', ['Artificial Intelligence']),
    ('AI Localization diagnostic', 'JOB_TERM', 'AI', ['AI']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Machine Learning', ['Machine Learning']),
    ('AI Localization diagnostic', 'JOB_TERM', 'ML', ['ML']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Large Language Models', ['Large Language Models']),
    ('AI Localization diagnostic', 'JOB_TERM', 'LLM', ['LLM']),
    ('AI Localization diagnostic', 'JOB_TERM', 'LLMs', ['LLMs']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Transformer Models', ['Transformer Models']),
    ('AI Localization diagnostic', 'JOB_TERM', 'transformer-based models', ['transformer-based models']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Model Training', ['Model Training']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Model Fine-Tuning', ['Model Fine-Tuning']),
    ('AI Localization diagnostic', 'JOB_TERM', 'fine-tuning', ['fine-tuning']),
    ('AI Localization diagnostic', 'JOB_TERM', 'fine-tune', ['fine-tune']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Model Deployment', ['Model Deployment']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Natural Language Processing', ['Natural Language Processing']),
    ('AI Localization diagnostic', 'JOB_TERM', 'NLP', ['NLP']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Neural Machine Translation', ['Neural Machine Translation']),
    ('AI Localization diagnostic', 'JOB_TERM', 'NMT', ['NMT']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Amazon Web Services', ['Amazon Web Services']),
    ('AI Localization diagnostic', 'JOB_TERM', 'AWS', ['AWS']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Amazon SageMaker', ['Amazon SageMaker']),
    ('AI Localization diagnostic', 'JOB_TERM', 'SageMaker', ['SageMaker']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Amazon Bedrock', ['Amazon Bedrock']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Bedrock', ['Bedrock']),
    ('AI Localization diagnostic', 'JOB_TERM', 'LangChain', ['LangChain']),
    ('AI Localization diagnostic', 'JOB_TERM', 'API', ['API']),
    ('AI Localization diagnostic', 'JOB_TERM', 'APIs', ['APIs']),
    ('AI Localization diagnostic', 'JOB_TERM', 'API Development', ['API Development']),
    ('AI Localization diagnostic', 'JOB_TERM', 'System Integration', ['System Integration']),
    ('AI Localization diagnostic', 'JOB_TERM', 'System Integrations', ['System Integrations']),
    ('AI Localization diagnostic', 'JOB_TERM', 'CI/CD', ['CI/CD']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Cloud-Native Architecture', ['Cloud-Native Architecture']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Translation Management Systems', ['Translation Management Systems']),
    ('AI Localization diagnostic', 'JOB_TERM', 'TMS', ['TMS']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Phrase', ['Phrase']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Passolo', ['Passolo']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Automated Post-Editing', ['Automated Post-Editing']),
    ('AI Localization diagnostic', 'JOB_TERM', 'APE', ['APE']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Quality Estimation', ['Quality Estimation']),
    ('AI Localization diagnostic', 'JOB_TERM', 'QE', ['QE']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Reference-Free Quality Estimation', ['Reference-Free Quality Estimation']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Sentence Alignment', ['Sentence Alignment']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Fuzzy Matching', ['Fuzzy Matching']),
    ('AI Localization diagnostic', 'JOB_TERM', 'COMET', ['COMET']),
    ('AI Localization diagnostic', 'JOB_TERM', 'BLEURT', ['BLEURT']),
    ('AI Localization diagnostic', 'JOB_TERM', 'BLEU', ['BLEU']),
    ('AI Localization diagnostic', 'JOB_TERM', 'chrF++', ['chrF++']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Translation Edit Rate', ['Translation Edit Rate']),
    ('AI Localization diagnostic', 'JOB_TERM', 'TER', ['TER']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Linguistic Quality Assurance', ['Linguistic Quality Assurance']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Multilingual Data Engineering', ['Multilingual Data Engineering']),
    ('AI Localization diagnostic', 'JOB_TERM', 'Multilingual Data Processing', ['Multilingual Data Processing']),
    ('Data Analyst_Maya Chen', 'SUMMARY', 'Experienced with data cleaning, KPI development, A/B testing, and communicating findings to non-technical stakeholders.', ['KPI development']),
    ('Industrial Electrician_Robert Wilson', 'EXPERIENCE', 'Troubleshoot motors, control panels, sensors, variable frequency drives, and industrial electrical equipment.', ['electrical equipment']),
    ('Industrial Electrician_Robert Wilson', 'EXPERIENCE', 'Assisted with industrial installations, cable termination, panel wiring, and equipment maintenance.', ['equipment maintenance']),
    ('Marketing Specialist_Sofia Martinez', 'EXPERIENCE', 'Conduct competitor and market research to identify opportunities and trends.', ['market research']),
    ('Data Engineer _Priya Nair', 'EXPERIENCE', 'Created SQL-based extraction and transformation workflows.', ['transformation']),
    ('Data Scientist_Daniel Patel', 'EXPERIENCE', 'Evaluate models using cross-validation, ROC-AUC, precision, recall, F1, MAE, and RMSE.', ['evaluate models']),
    ('Machine Learning Engineer_Alex Morgan', 'EXPERIENCE', 'CloudForge AI — Machine Learning Engineer', ['AI']),
    ('Data Analyst_Maya Chen', 'EXPERIENCE', 'Partner with marketing and operations teams to investigate trends and recommend process improvements.', ['Marketing', 'Operations']),
    ('Industrial Electrician_Robert Wilson', 'EXPERIENCE', 'Performed electrical testing under supervision and maintained job documentation.', ['supervision']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with AWS services.', ['AWS']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with AWS services such as SageMaker and Bedrock.', ['AWS', 'SageMaker', 'Bedrock']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Machine Learning models', ['Machine Learning']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Hands-on experience training, fine-tuning, and deploying machine learning models.', ['Machine Learning', 'fine-tuning']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Transformer-based models', ['transformer-based models']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Fine-tune transformer-based models using Hugging Face.', ['transformer-based models', 'fine-tune']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience working with Translation Management Systems such as Phrase, Passolo, or similar platforms.', ['Translation Management Systems', 'Phrase', 'Passolo']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Benchmark translation performance using BLEU, chrF++, TER, COMET, and other NLP evaluation metrics.', ['NLP', 'COMET', 'BLEU', 'chrF++', 'TER']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience developing APIs using Python.', ['APIs']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with AWS and Amazon SageMaker.', ['AWS', 'Amazon SageMaker', 'SageMaker']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Hands-on experience with NLP applications.', ['NLP']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience working with large language models.', ['Large Language Models']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience building cloud-native architecture and CI/CD pipelines.', ['CI/CD', 'Cloud-Native Architecture']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with ML programming languages.', ['ML']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Master of Laws (LLM).', ['LLM']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'The patient received 5 ml of medication.', ['ML']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with model fine-tuning and model deployment.', ['Model Fine-Tuning', 'fine-tuning', 'Model Deployment']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Develop AI applications using LangChain and Amazon Bedrock.', ['AI', 'Amazon Bedrock', 'Bedrock', 'LangChain']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with API development using Python.', ['API', 'API Development']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Build neural machine translation systems.', ['Neural Machine Translation']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Experience with AWS Bedrock and machine learning model training.', ['Machine Learning', 'Model Training', 'AWS', 'Bedrock']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'We walked across the exposed bedrock.', ['Bedrock']),
    ('AI Localization sentence diagnostic', 'JOB_TERM', 'Build AI and LLM applications using Python.', ['AI', 'LLM']),
]


INDEXES = ('canonical_term_to_ids','term_to_ids','compact_term_to_ids',
           'ambiguous_lookup','contextual_term_to_ids')

def ids_at(state, index, key):
    return set(getattr(state,index).get(key, ()))

def describe(state, ids):
    return [{'id': sid, 'name': state.skill_lookup.get(sid,{}).get('skill_name','')}
            for sid in sorted(ids)]

def dump_csv(path, rows):
    fields = list(dict.fromkeys(k for row in rows for k in row)) or ['empty']
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        for row in rows:
            w.writerow({k:json.dumps(v,ensure_ascii=False,default=str) if isinstance(v,(list,dict,tuple)) else v
                        for k,v in row.items()})

def first_alias_rule(m, row, skill):
    """Mirror the current rule order for an explanation, then verify using actual function."""
    t=row['normalized_alias']; typ=row['alias_type']; q=row['alias_quality']; res=row['resolution_type']
    if not skill['is_active']: return 'INACTIVE_SKILL'
    if row['is_approved'] is not True: reason='NOT_APPROVED'
    elif row['alias_status']!='APPROVED': reason='STATUS_NOT_APPROVED'
    elif res=='AMBIGUOUS_ALIAS': reason='AMBIGUOUS_ALIAS'
    elif not t: reason='EMPTY_NORMALIZATION'
    elif t in m.GENERIC_ALIAS_BLACKLIST: reason='GENERIC_ALIAS_BLACKLIST'
    elif t in m.CONTEXT_DEPENDENT_ALIAS_BLACKLIST or len(t.replace(' ',''))<=2: reason='CONTEXT_OR_LENGTH_LE_2'
    elif (skill['normalized_name'],t) in m.UNSAFE_SPECIFICITY_ALIASES: reason='UNSAFE_SPECIFICITY'
    elif typ=='CANONICAL': reason='ELIGIBLE_CANONICAL_ALIAS'
    elif typ not in {'SOURCE_ALIAS','EXPLICIT_ALIAS'}: reason='UNSUPPORTED_ALIAS_TYPE'
    elif res=='REVIEWED_SAFE' and q=='SAFE': reason='ELIGIBLE_REVIEWED_SAFE'
    elif typ=='EXPLICIT_ALIAS' and q=='UNSAFE': reason='EXPLICIT_UNSAFE'
    elif t==skill['normalized_name']: reason='ELIGIBLE_CANONICAL_SPELLING'
    elif len(t.split())==1 and len(t)<=5: reason='SINGLE_WORD_LENGTH_LE_5'
    elif len(t.split())==1 and t not in skill['normalized_name']: reason='SINGLE_WORD_NOT_IN_CANONICAL'
    elif typ=='EXPLICIT_ALIAS' and q!='SAFE': reason='EXPLICIT_ALIAS_NOT_SAFE'
    else: reason='ELIGIBLE'
    actual=m._eligible_alias(row,skill)
    if actual != reason.startswith('ELIGIBLE'): return 'RULE_EXPLANATION_MISMATCH'
    return reason

def read_snapshot(url):
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(url,row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            cur.execute("SELECT current_database() AS database_name, current_setting('transaction_read_only') AS read_only")
            meta=cur.fetchone()
            if meta['database_name']!='career_compass_repair_test':
                raise RuntimeError('Wrong database: '+meta['database_name']+' (expected career_compass_repair_test)')
            if meta['read_only']!='on': raise RuntimeError('Transaction is not read only')
            # Same fields as production index, plus inactive records for diagnostics.
            cur.execute('''SELECT id::text AS db_skill_id, library_key, name, normalized_name,
                           source_label, concept_id::text AS db_concept_id, is_active
                           FROM public.skills ORDER BY library_key''')
            skills=cur.fetchall()
            cur.execute('''SELECT a.id::text AS alias_id, a.skill_id::text AS db_skill_id,
                           a.alias, a.normalized_alias, a.compact_alias, a.alias_type,
                           a.alias_source, a.alias_status, a.alias_quality, a.is_approved,
                           a.resolution_type, a.library_version_id::text AS library_version_id
                           FROM public.skill_aliases a JOIN public.skills s ON s.id=a.skill_id
                           ORDER BY a.id''')
            aliases=cur.fetchall()
    return meta,skills,aliases

def audit_index(m, cached, fresh, skills, aliases, terms):
    norm=m.normalize_text; compact=m.compact_normalize
    targets={t:(norm(t) or '',compact(norm(t) or '') or '') for t in terms}
    by_compact=defaultdict(set); by_norm=defaultdict(set)
    for t,(n,c) in targets.items():
        if n: by_norm[n].add(t)
        if c: by_compact[c].add(t)
    # Preserve stored keys separately from runtime keys; never trust stored normalization alone.
    lookup={s['db_skill_id']:dict(s,normalized_name=m._runtime_term(s,'name','normalized_name')) for s in skills}
    matches=defaultdict(list)
    def record(t,row,skill,kind,n,c,stored_n,stored_c,rule):
        sid=skill['library_key']; preferred=fresh.source_to_preferred.get(sid,'')
        matches[t].append(dict(term=t,record_type=kind,db_skill_id=skill['db_skill_id'],
            library_key=sid,canonical_name=skill['name'],concept_id=skill['db_concept_id'],
            active=skill['is_active'],preferred_id=preferred,
            preferred_name=fresh.skill_lookup.get(preferred,{}).get('skill_name',''),
            raw_surface=row.get('alias',skill['name']),stored_normalized=stored_n,
            runtime_normalized=n,stored_compact=stored_c,runtime_compact=c,
            normalized_equal=bool(n and targets[t][0]==n),compact_equal=bool(c and targets[t][1]==c),
            stored_key_equal=bool(stored_n and targets[t][0]==stored_n),
            alias_id=row.get('alias_id',''),alias_type=row.get('alias_type',''),
            alias_status=row.get('alias_status',''),alias_quality=row.get('alias_quality',''),
            is_approved=row.get('is_approved',''),resolution_type=row.get('resolution_type',''),
            alias_source=row.get('alias_source',''),library_version_id=row.get('library_version_id',''),
            first_eligibility_rule=rule))
    for s in skills:
        skill=lookup[s['db_skill_id']]; n=skill['normalized_name']; c=compact(n) if n else ''
        for t in by_norm[n]|by_compact[c]|by_norm[s['normalized_name'] or '']:
            record(t,s,skill,'CANONICAL',n,c,s['normalized_name'],'',
                   'CANONICAL_CANDIDATE' if s['is_active'] else 'INACTIVE_SKILL')
    for a in aliases:
        skill=lookup[a['db_skill_id']]; n=m._runtime_term(a,'alias','normalized_alias'); c=compact(n) if n else ''
        for t in by_norm[n]|by_compact[c]|by_norm[a['normalized_alias'] or '']|by_compact[a['compact_alias'] or '']:
            rule=first_alias_rule(m,dict(a,normalized_alias=n,compact_alias=c),skill)
            record(t,a,skill,'ALIAS',n,c,a['normalized_alias'],a['compact_alias'],rule)
    summaries=[]; details=[]
    for t,(n,c) in targets.items():
        rows=matches[t]; details.extend(rows)
        keys={idx:c if idx=='compact_term_to_ids' else n for idx in INDEXES}
        ci={i:ids_at(cached,i,k) for i,k in keys.items()}; fi={i:ids_at(fresh,i,k) for i,k in keys.items()}
        exact=ci['term_to_ids']; comp=ci['compact_term_to_ids']; amb=ci['ambiguous_lookup']; ctx=ci['contextual_term_to_ids']
        actual_rows=[r for r in rows if r['normalized_equal'] or r['compact_equal']]
        active=[r for r in actual_rows if r['active']]
        reviewed=[sid for sid in ctx if m.policy_for(n,cached.skill_lookup[sid]['skill_name'])]
        # Status is mechanical; it does not certify semantic equivalence.
        if ci!=fi: status='CACHE_DB_INDEX_DIFFERENCE'
        elif exact or comp: status='DIRECT_INDEX_AVAILABLE'
        elif ctx: status='CONTEXTUAL_POLICY_AVAILABLE' if reviewed else 'CONTEXTUAL_NO_POLICY'
        elif amb: status='AMBIGUOUS_INDEX'
        elif n in cached.ambiguous_lookup: status='AMBIGUOUS_INDEX_EMPTY_IDS'
        elif active: status='ACTIVE_RECORD_NOT_INDEXED'
        elif actual_rows: status='INACTIVE_RECORD_ONLY'
        elif rows: status='STORED_KEY_ONLY_NORMALIZATION_DIFF'
        else: status='NO_EXACT_OR_COMPACT_DB_SURFACE'
        s=dict(term=t,normalized=n,compact=c,status=status,db_matching_records=len(rows),
               active_runtime_surface_records=len(active),inactive_runtime_surface_records=len(actual_rows)-len(active),
               alias_rule_counts=dict(Counter(r['first_eligibility_rule'] for r in active)),
               contextual_policy_ids=reviewed,cache_matches_fresh=(ci==fi))
        for idx in INDEXES:
            s['cached_'+idx]=describe(cached,ci[idx]);s['fresh_'+idx]=describe(fresh,fi[idx])
        # Show potential canonical-name expansions, not automatic equivalences.
        if not active and n:
            pattern=re.compile(r'(?<!\S)'+re.escape(n)+r'(?!\S)')
            hints=[{'id':v['library_key'],'name':v['name']} for v in lookup.values()
                   if v['is_active'] and pattern.search(v['normalized_name'])]
            s['canonical_name_contains_count']=len(hints);s['canonical_name_hints']=hints[:12]
        summaries.append(s)
    return summaries,details

def run_probes(engine,m,state,groups):
    summaries=[];audit=[]
    for source,section,text,terms in groups:
        # JOB_TERM is a stand-alone core test, not a full job posting run.
        actual_section='OTHER' if section=='JOB_TERM' else section
        contexts=[]
        raw=engine.extract_exact_candidates(text,location=source,section=actual_section,contextual_audit=contexts)
        final=engine.consolidate_exact_matches(raw)
        sentences=[m.normalize_text(s) or '' for s in engine.split_sentences(text)]
        for term in terms:
            n=m.normalize_text(term) or ''; pattern=re.compile(r'(?<!\S)'+re.escape(n)+r'(?!\S)') if n else None
            spans=[(i,x.start(),x.end()) for i,s in enumerate(sentences) for x in pattern.finditer(s)] if pattern else []
            same=[];inside=[];enclosing=[];partial=[];suppressed=[];unknown=[];decisions=[]
            for r in raw+contexts:
                a,b=r.get('match_start'),r.get('match_end'); i=r.get('sentence_index')
                context_row='context_decision' in r and 'match_type' not in r
                kind=''
                if a is None or b is None:
                    if m.normalize_text(r.get('matched_term',''))==n: kind='UNALIGNED_TERM'
                else:
                    relations=[]
                    for j,start,end in spans:
                        if i!=j or a>=end or b<=start: continue
                        relations.append('SAME_SPAN' if (a,b)==(start,end) else 'INSIDE_TERM' if start<=a and b<=end else 'ENCLOSING_TERM' if a<=start and end<=b else 'PARTIAL_OVERLAP')
                    if relations: kind=next(k for k in ('SAME_SPAN','INSIDE_TERM','ENCLOSING_TERM','PARTIAL_OVERLAP') if k in relations)
                if not kind: continue
                audit.append(dict(r,probe_term=term,probe_source=source,probe_section=section,span_relation=kind,audit_stream='CONTEXT' if context_row else 'EXTRACTION'))
                entry={'id':r.get('skill_id'),'name':r.get('skill_name'),'relation':kind}
                if context_row:
                    decisions.append(dict(entry,decision=r.get('context_decision'),reason=r.get('context_reason')));continue
                if kind=='UNALIGNED_TERM': unknown.append(entry)
                if r.get('overlap_status')=='SUPPRESSED':
                    suppressed.append(dict(entry,reason=r.get('overlap_reason'),winner=r.get('suppressed_by_term')));continue
                if kind=='SAME_SPAN': same.append(entry)
                elif kind=='INSIDE_TERM': inside.append(entry)
                elif kind=='ENCLOSING_TERM': enclosing.append(entry)
                elif kind=='PARTIAL_OVERLAP': partial.append(entry)
            if not spans: status='TERM_SPAN_NOT_FOUND'
            elif same: status='ACCEPTED_SAME_SPAN'
            elif unknown: status='UNALIGNED_CANDIDATE_REVIEW'
            elif suppressed: status='SUPPRESSION_REVIEW'
            elif decisions: status='CONTEXT_DECISION_REVIEW'
            elif inside or enclosing or partial: status='OTHER_SPAN_MATCH_REVIEW'
            else: status='NO_CANDIDATE_AT_TERM_SPAN'
            summaries.append(dict(source=source,section=section,term=term,context=text,status=status,
                                  occurrence_count=len(spans),same_span_accepted=same,inside_term_accepted=inside,
                                  enclosing_term_accepted=enclosing,partial_overlap_accepted=partial,
                                  suppressed_candidates=suppressed,unaligned_candidates=unknown,
                                  contextual_decisions=decisions,all_final_skills=[{'id':r['skill_id'],'name':r['skill_name']} for r in final]))
    return summaries,audit

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cache',type=Path,default=ROOT/'data/matcher_cache/n3_v2_5_contextual.pkl')
    ap.add_argument('--output',type=Path,default=ROOT/'evaluation/results/Matcher_Audit')
    ap.add_argument('--extra',type=Path,help='Optional UTF-8 CSV with term, context, section, source columns')
    args=ap.parse_args()
    if args.output.exists() and any(args.output.iterdir()): raise SystemExit('Output exists; choose a new --output folder.')
    if not args.cache.is_file(): raise SystemExit(f'Missing trusted local cache: {args.cache}')
    os.environ['N3_MATCHER_CACHE']=str(args.cache.resolve())
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    from extraction import matcher_db as m, n3_v2 as engine
    if m.MATCHER_RULE_VERSION!='n3v2-dbindex-3-context' or engine.OVERLAP_RULE_VERSION!='v2.6-span-1' or engine.CONTEXT_RULE_VERSION!='v2.5-context-1':
        raise SystemExit('This audit targets the frozen V2.5 engine.')
    url=os.environ.get('DATABASE_URL')
    if not url: raise SystemExit('Set DATABASE_URL to the repair test database.')
    state=m.get_matcher()
    meta,skills,aliases=read_snapshot(url)
    active=[s for s in skills if s['is_active']]; active_ids={s['db_skill_id'] for s in active}
    fresh=m.build_state(active,[a for a in aliases if a['db_skill_id'] in active_ids])
    groups=list(SEED_GROUPS)
    if args.extra:
        with args.extra.open(encoding='utf-8-sig',newline='') as f:
            for r in csv.DictReader(f):
                term=r['term'].strip()
                if term: groups.append((r.get('source') or 'Additional probe',r.get('section') or 'OTHER',r.get('context') or term,[term]))
    terms=sorted({t for _,_,_,ts in groups for t in ts},key=str.casefold)
    summaries,details=audit_index(m,state,fresh,skills,aliases,terms)
    probes,candidates=run_probes(engine,m,state,groups)
    # Compare full mappings, not merely counts. Timestamp equality is not required.
    drift={}
    for idx in INDEXES+('source_to_preferred','skill_lookup','alias_quality_lookup'):
        a=getattr(state,idx);b=getattr(fresh,idx)
        drift[idx]=sum(a.get(k)!=b.get(k) for k in set(a)|set(b))
    args.output.mkdir(parents=True,exist_ok=True)
    for name,rows in [('term_summary',summaries),('database_records',details),('context_probes',probes),('candidate_audit',candidates)]:
        dump_csv(args.output/f'{name}.csv',rows)
    # Aggregate exact first-failing rule per distinct alias record, not repeated seed occurrences.
    unique_alias={r['alias_id']:r for r in details if r['alias_id'] and r['active'] and r['normalized_equal']}
    reasons=[dict(rule=k,distinct_active_alias_records=v) for k,v in Counter(r['first_eligibility_rule'] for r in unique_alias.values()).most_common()]
    dump_csv(args.output/'rule_summary.csv',reasons)
    info=dict(database=meta,cache=str(args.cache.resolve()),cache_built_at=state.built_at,matcher_rule=state.rule_version,
              contextual_rule=engine.CONTEXT_RULE_VERSION,overlap_rule=engine.OVERLAP_RULE_VERSION,
              cached_skill_count=state.skill_count,cached_alias_count=state.alias_count,
              fresh_skill_count=fresh.skill_count,fresh_alias_count=fresh.alias_count,
              full_mapping_differences=drift,term_count=len(terms),probe_count=len(probes),
              mechanical_status_counts=dict(Counter(r['status'] for r in summaries)),
              probe_status_counts=dict(Counter(r['status'] for r in probes)),
              note='Surface matching and rule traces are not semantic validation. Core probes bypass document/job parsing. Fresh index built in memory; extraction uses existing trusted cache. No database/cache writes.')
    (args.output/'audit_metadata.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(info,indent=2,ensure_ascii=False));print('Reports:',args.output)
    if any(drift.values()): print('WARNING: current SQL/index differs from cache. Resolve provenance before interpreting extraction discrepancies.')

if __name__=='__main__': main()
