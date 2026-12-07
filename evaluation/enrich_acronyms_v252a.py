"""Career Compass V2.5.2A: discover, review, preview, optionally commit NEW acronym aliases.
Default: read-only discovery. --review: read-only simulation. --review --commit: guarded insert.
Run from the project root. Reuses the frozen V2.5.1 matcher and local trusted cache.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, os, re, sys, uuid
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DB = 'career_compass_repair_test'
RULE = 'n3v2-dbindex-3-context'
CONTEXT = 'v2.5-context-1'
PATTERN = re.compile(r'\(([A-Z][A-Z0-9]{2,11})\)\s*$')
STOP = {'a','an','and','as','at','by','for','from','in','of','on','or','the','to','with'}
MAPS = ('canonical_term_to_ids','term_to_ids','compact_term_to_ids','ambiguous_lookup',
        'contextual_term_to_ids','source_to_preferred','skill_lookup','alias_quality_lookup')
SOURCE = 'manual_review'
FIELDS = ['candidate_id','snapshot_sha256','acronym','normalized_alias','compact_alias',
          'db_skill_id','library_key','canonical_name','preferred_id','preferred_name',
          'initials_match','status','reason','derived_concepts','existing_surfaces','decision','review_note']


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def initials_match(expansion, acronym):
    # Support both "HyperText" and "Hypertext" only when the observed initials agree.
    # No invented expansions; case changes are used solely as extra initial boundaries.
    variants = (expansion, re.sub(r'(?<=[a-z0-9])(?=[A-Z])', ' ', expansion))
    for text in variants:
        words = re.findall(r'[A-Za-z0-9]+', text)
        for seq in (words, [w for w in words if w.lower() not in STOP]):
            if ''.join(w[0].upper() for w in seq) == acronym:
                return True
    return False


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                    default=str, separators=(',', ':')).encode()).hexdigest()


def read_rows(cur):
    cur.execute('''SELECT id::text AS db_skill_id, library_key, name, normalized_name,
                   source_label, concept_id::text AS db_concept_id, is_active
                   FROM public.skills ORDER BY library_key''')
    skills = cur.fetchall()
    cur.execute('''SELECT id::text AS alias_id, skill_id::text AS db_skill_id, alias,
                   normalized_alias, compact_alias, alias_type, alias_source,
                   alias_status, alias_quality, is_approved, resolution_type,
                   library_version_id::text AS library_version_id
                   FROM public.skill_aliases ORDER BY id''')
    return skills, cur.fetchall()


def active_rows(skills, aliases):
    active = [s for s in skills if s['is_active'] is True]
    ids = {s['db_skill_id'] for s in active}
    return active, [a for a in aliases if a['db_skill_id'] in ids]


def mapping_diff(a, b):
    return {name: sum(x.get(k) != y.get(k) for k in x.keys() | y.keys())
            for name in MAPS for x,y in [(getattr(a,name),getattr(b,name))]}


def discover(m, state, skills, aliases, snapshot):
    by_uuid = {s['db_skill_id']:s for s in skills}
    def preferred(s):
        # Inactive records intentionally count as separate safety evidence.
        return state.source_to_preferred.get(s['library_key'], 'INACTIVE:' + s['db_skill_id'])
    def keys(raw):
        n = m.normalize_text(raw or '') or ''
        return n, (m.compact_normalize(n) or '') if n else ''
    derived = defaultdict(list)
    surfaces = defaultdict(list)
    # All canonical names, including inactive records, participate in the check.
    for s in skills:
        n,c = keys(s['name'] or s['normalized_name'])
        if c:
            surfaces[c].append(dict(kind='CANONICAL', raw=s['name'], skill=s['name'],
                                    preferred_id=preferred(s), active=s['is_active']))
        name = s['name'] or ''
        match = PATTERN.search(name)
        if not match:
            continue
        acronym = match.group(1)
        n,c = keys(acronym)
        if not c:
            continue
        derived[c].append((s,acronym,n,initials_match(name[:match.start()], acronym)))
    # All aliases participate, regardless of approval status or library version.
    for a in aliases:
        s = by_uuid.get(a['db_skill_id'])
        if s is None:
            continue
        n,c = keys(a['alias'] or a['normalized_alias'])
        if c:
            surfaces[c].append(dict(kind='ALIAS', raw=a['alias'], skill=s['name'],
                                    preferred_id=preferred(s), active=s['is_active'],
                                    alias_id=a['alias_id'], status=a['alias_status'],
                                    quality=a['alias_quality'], approved=a['is_approved'],
                                    resolution=a['resolution_type']))
    rows=[]
    for c, observations in sorted(derived.items()):
        groups = defaultdict(list)
        for s,raw,n,initials in observations:
            if s['is_active'] is True:
                groups[(n,preferred(s))].append((s,raw,initials))
        all_concepts = sorted({preferred(s) for s,_,_,_ in observations})
        hits = surfaces[c]
        for (n,target), parents in sorted(groups.items()):
            # Prefer positive initialism evidence, then the actual preferred canonical record.
            s,raw,initials = min(parents, key=lambda v:(not v[2],v[0]['library_key']!=target,v[0]['library_key']))
            direct=set(state.term_to_ids.get(n,()))
            compact=set(state.compact_term_to_ids.get(c,()))
            info=state.skill_lookup[target]
            if direct == compact == {target}:
                status,reason='ALREADY_INDEXED','Exact and compact mapping already resolve to the intended concept'
            elif len(all_concepts)>1 or any(h['preferred_id']!=target for h in hits):
                status,reason='DEFER_COLLISION','Other derived concept or existing exact/compact surface; includes inactive and rejected records'
            elif n in m.POLICIES or n in m.CONTEXT_DEPENDENT_ALIAS_BLACKLIST or n in m.GENERIC_ALIAS_BLACKLIST:
                status,reason='DEFER_POLICY','Existing contextual or generic safety policy'
            elif n in state.ambiguous_lookup or n in state.contextual_term_to_ids:
                status,reason='DEFER_POLICY','Current ambiguity/context index entry'
            elif hits or direct or compact:
                status,reason='REVIEW_EXISTING','Surface already exists; no duplicate alias or promotion in this phase'
            elif not initials:
                status,reason='DEFER_INITIALS','Initials of the observed expansion do not agree'
            elif not re.fullmatch(r'[a-z][a-z0-9]{2,11}',n) or c!=n:
                status,reason='DEFER_NORMALIZATION','Runtime normalization is outside the first-pass scope'
            else:
                status,reason='REVIEW_NEW_ALIAS','No observed exact/compact collision; human semantic and usage review required'
            row=dict(candidate_id=digest([s['db_skill_id'],raw,n,c,target])[:24],snapshot_sha256=snapshot,
                     acronym=raw,normalized_alias=n,compact_alias=c,db_skill_id=s['db_skill_id'],
                     library_key=s['library_key'],canonical_name=s['name'],preferred_id=target,
                     preferred_name=info['skill_name'],initials_match=str(initials),status=status,reason=reason,
                     derived_concepts=json.dumps(all_concepts,ensure_ascii=False),
                     existing_surfaces=json.dumps(hits,ensure_ascii=False),decision='DEFER',review_note='')
            rows.append(row)
    return rows


def write_csv(path, rows, fields=FIELDS):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)


def review_rows(path, candidates):
    current={r['candidate_id']:r for r in candidates}
    selected=[]; seen=set()
    with path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        require(set(FIELDS)<=set(reader.fieldnames or ()), 'Review CSV missing columns')
        for row in reader:
            cid=row['candidate_id']
            require(cid not in seen,'Duplicate review candidate: '+cid); seen.add(cid)
            decision=row['decision'].strip().upper()
            require(decision in {'DEFER','REJECT','APPROVE_DIRECT'},'Unknown decision: '+decision)
            # A blank or rejected row does not produce any database changes.
            if decision!='APPROVE_DIRECT': continue
            target=current.get(cid)
            require(target is not None,'Unknown/stale approved candidate: '+cid)
            require(target['status']=='REVIEW_NEW_ALIAS','Not eligible for direct approval: '+row['acronym'])
            for key in FIELDS:
                if key not in {'decision','review_note'}:
                    require(row[key]==str(target[key]),'Review row changed or stale: '+cid+' / '+key)
            require(row['review_note'].strip(),'A semantic/ambiguity review note is required: '+row['acronym'])
            selected.append(dict(target, decision=decision,review_note=row['review_note'].strip()))
    require(0<len(selected)<=25,'Approve between 1 and 25 new aliases per checkpoint')
    require(len({r['compact_alias'] for r in selected})==len(selected),'Selected proposals collide')
    return selected


def alias_plan(selected):
    return [dict(alias_id=str(uuid.uuid4()),db_skill_id=r['db_skill_id'],alias=r['acronym'],
                 normalized_alias=r['normalized_alias'],compact_alias=r['compact_alias'],
                 alias_type='EXPLICIT_ALIAS',alias_source=SOURCE,alias_status='APPROVED',
                 alias_quality='SAFE',is_approved=True,resolution_type='REVIEWED_SAFE',
                 library_version_id=None) for r in selected]


def check_preview(before, after, selected):
    expected={name:dict(getattr(before,name)) for name in MAPS}
    for r in selected:
        n,c,sid=r['normalized_alias'],r['compact_alias'],r['preferred_id']
        require(n not in expected['term_to_ids'] and c not in expected['compact_term_to_ids'],
                'Expected a genuinely new exact and compact key: '+n)
        expected['term_to_ids'][n]={sid}
        expected['compact_term_to_ids'][c]={sid}
        expected['alias_quality_lookup'][(n,sid)]='SAFE'
    for name, values in expected.items():
        actual=getattr(after,name)
        changed=[k for k in actual.keys() | values.keys() if actual.get(k)!=values.get(k)]
        require(not changed, f'Unexpected {name} mapping changes: {changed[:10]}')
    require(after.skill_count==before.skill_count,'Skill count changed')
    require(after.alias_count==before.alias_count+len(selected),'Unexpected alias count')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cache',type=Path,default=ROOT/'data/matcher_cache/n3_v2_5_1_alias_repair.pkl')
    ap.add_argument('--output',type=Path,default=ROOT/'evaluation/results/V2_5_2A_Discovery')
    ap.add_argument('--review',type=Path,help='Reviewed CSV; default with this flag is read-only preview')
    ap.add_argument('--commit',action='store_true',help='Explicitly insert approved rows after full validation')
    args=ap.parse_args()
    require(not args.commit or args.review is not None,'--commit requires --review')
    require(not args.output.exists() or (args.output.is_dir() and not any(args.output.iterdir())),
            'Output already exists; use a new --output directory')
    require(args.cache.is_file(),'Missing trusted V2.5.1 cache: '+str(args.cache))
    os.environ['N3_MATCHER_CACHE']=str(args.cache.resolve())
    from dotenv import load_dotenv
    load_dotenv(ROOT/'.env')
    from extraction import matcher_db as m
    import psycopg
    from psycopg.rows import dict_row
    require(m.MATCHER_RULE_VERSION==RULE and m.CONTEXT_RULE_VERSION==CONTEXT,'Expected V2.5 matcher rules')
    url=os.environ.get('DATABASE_URL'); require(url,'Set DATABASE_URL first')
    cached=m.get_matcher()
    # Fingerprint reviewed inputs and actual runtime source files, not the cache timestamp alone.
    code_hashes={name:hashlib.sha256((ROOT/'extraction'/name).read_bytes()).hexdigest()
                 for name in ('matcher_db.py','normalization.py','contextual_resolution.py','n3_v2.py')}
    args.output.mkdir(parents=True,exist_ok=True)
    conn=psycopg.connect(url,row_factory=dict_row)
    try:
        with conn.cursor() as cur:
            if not args.commit:
                cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            else:
                cur.execute('SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ WRITE')
            cur.execute("SELECT current_database() AS database_name, current_setting('transaction_read_only') AS read_only")
            meta=cur.fetchone()
            require(meta['database_name']==DB,'Wrong database; expected '+DB)
            require(meta['read_only']==('off' if args.commit else 'on'),'Unexpected transaction mode')
            if args.commit:
                cur.execute("SET LOCAL lock_timeout = '5s'")
                # Block concurrent writers until the guarded insertion is complete; reads remain possible.
                cur.execute('LOCK TABLE public.skills, public.skill_aliases IN SHARE ROW EXCLUSIVE MODE')
            skills,aliases=read_rows(cur)
            snapshot=digest([skills,aliases,code_hashes])
            active,active_aliases=active_rows(skills,aliases)
            before=m.build_state(active,active_aliases)
            drift=mapping_diff(cached,before)
            require(not any(drift.values()) and cached.skill_count==before.skill_count and cached.alias_count==before.alias_count,
                    'Cache and current database differ; stop rather than mixing checkpoints: '+str(drift))
            rows=discover(m,before,skills,aliases,snapshot)
            report=dict(mode='COMMIT' if args.commit else ('PREVIEW' if args.review else 'DISCOVERY'),
                        database=meta,matcher_rule=RULE,contextual_rule=CONTEXT,cache=str(args.cache.resolve()),
                        snapshot_sha256=snapshot,source_hashes=code_hashes,active_skills=len(active),
                        active_aliases=len(active_aliases),cache_mapping_differences=drift,
                        candidate_rows=len(rows),status_counts=dict(Counter(r['status'] for r in rows)),
                        committed=False)
            write_csv(args.output/'acronym_candidates.csv',rows)
            write_csv(args.output/'acronym_review.csv',[r for r in rows if r['status']=='REVIEW_NEW_ALIAS'])
            if args.review:
                selected=review_rows(args.review,rows)
                plan=alias_plan(selected)
                # Simulate the full matcher, not just the individual eligibility condition.
                after=m.build_state(active,active_aliases+plan)
                check_preview(before,after,selected)
                write_csv(args.output/'approved_review.csv',selected)
                write_csv(args.output/'insert_plan.csv',plan,list(plan[0]))
                report.update(approved_count=len(selected),preview_mapping_differences=mapping_diff(before,after),
                              simulation='PASS')
                if args.commit:
                    # Insert exactly the reviewed new rows. No ON CONFLICT DO NOTHING or automatic promotion.
                    for a in plan:
                        cur.execute('''INSERT INTO public.skill_aliases
                            (id, skill_id, alias, normalized_alias, compact_alias, alias_type, alias_source,
                             alias_status, alias_quality, is_approved, resolution_type, library_version_id)
                            VALUES (%s::uuid,%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL)''',
                            tuple(a[k] for k in ('alias_id','db_skill_id','alias','normalized_alias','compact_alias',
                                'alias_type','alias_source','alias_status','alias_quality','is_approved','resolution_type')))
                        require(cur.rowcount==1,'Unexpected INSERT rowcount')
                    live_s,live_a=read_rows(cur)
                    require(live_s==skills,'Unexpected skill row changes')
                    existing={a['alias_id']:a for a in aliases}
                    inserted={a['alias_id']:a for a in plan}
                    actual={a['alias_id']:a for a in live_a}
                    require(actual==dict(existing,**inserted),'Unexpected alias record changes')
                    aa,bb=active_rows(live_s,live_a)
                    actual_state=m.build_state(aa,bb)
                    check_preview(before,actual_state,selected)
                    require(not any(mapping_diff(after,actual_state).values()),'Actual SQL state differs from simulation')
                    # Save the exact committed IDs/review evidence before attempting commit.
                    (args.output/'run_metadata.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        if args.commit:
            conn.commit(); report['committed']=True
        else:
            conn.rollback()
        (args.output/'run_metadata.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
        print(json.dumps(report,indent=2,ensure_ascii=False))
        print('Reports:',args.output.resolve())
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__=='__main__':
    main()
