"""Run N3 SQL baseline (V2.4B backups) without replacing live extraction files."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import os
import sys
import time
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MANIFEST = ['document_id','filename','sha256','status','segment_count','skill_count','parse_ms','extract_ms','total_ms','error']
SKILLS = ['document_id','skill_id','skill_name','source','methods','matched_terms','quality_status','evidence_count']
EVIDENCE = ['document_id','skill_id','skill_name','segment_index','location','section','sentence','sentence_index','match_start','match_end','span_coordinate','matched_term','match_type','alias_quality','context_decision','context_reason','positive_evidence','negative_evidence']
AUDIT = EVIDENCE + ['raw_surface','overlap_status','overlap_reason','suppressed_by_skill_id','suppressed_by_term','final_disposition']
SEGMENTS = ['document_id','segment_index','location','section','text']

def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        for row in rows:
            w.writerow({k: json.dumps(v, ensure_ascii=False, default=str) if isinstance(v,(dict,list,tuple,set)) else v for k,v in row.items()})

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(resumes, output, cache, expected, snapshot, rebuild=False):
    files = sorted(p for p in resumes.iterdir() if p.is_file() and p.suffix.lower() in {'.docx','.pdf','.txt'} and not p.name.startswith('~$'))
    if len(files) != expected:
        raise SystemExit(f'Expected {expected} resumes, found {len(files)}. Use a folder containing only the intended documents or explicitly change --expected-count.')
    if len({p.stem.casefold() for p in files}) != len(files):
        raise SystemExit('Duplicate document stems. Keep only one format per resume.')
    if output.exists() and any(output.iterdir()):
        raise SystemExit(f'Output already exists: {output}. Choose a fresh --output folder.')
    if rebuild and cache.exists():
        raise SystemExit(f'Refusing to overwrite cache: {cache}')
    if not rebuild and not cache.is_file():
        raise SystemExit(f'Cache not found: {cache}')
    os.environ['N3_MATCHER_CACHE'] = str(cache.resolve())
    from extraction import n3_v2 as engine
    from extraction.matcher_db import get_matcher, build_cache
    if rebuild:
        from dotenv import dotenv_values
        from psycopg.conninfo import conninfo_to_dict
        url = os.environ.get('DATABASE_URL') or dotenv_values(ROOT / '.env').get('DATABASE_URL')
        if not url:
            raise SystemExit('DATABASE_URL is missing. Set it to career_compass_repair_test.')
        try:
            dbname = conninfo_to_dict(url).get('dbname')
        except Exception:
            raise SystemExit('DATABASE_URL is not a psycopg-compatible PostgreSQL connection string.') from None
        if dbname != 'career_compass_repair_test':
            raise SystemExit('Refusing fresh build: DATABASE_URL must target career_compass_repair_test.')
        # The frozen matcher build executes SELECT queries only.
        build_cache(database_url=url, cache_path=cache)
    start = time.perf_counter(); state = get_matcher(); load_ms = (time.perf_counter()-start)*1000
    if state.rule_version != 'n3v2-dbindex-2' or hasattr(engine,'CONTEXT_RULE_VERSION') or hasattr(engine,'OVERLAP_RULE_VERSION'):
        raise SystemExit('Unexpected engine/cache version. Expected the pre-V2.6 V2.4B SQL baseline.')
    print(f'Baseline cache: {state.skill_count} skills, {state.alias_count} aliases')
    if (state.skill_count,state.alias_count) != (46308,89844):
        print('WARNING: counts differ from the historical repaired-library snapshot; do not assume identical library data.')
    output.mkdir(parents=True, exist_ok=True)
    manifest=[]; skills=[]; evidence=[]; audit=[]; contexts=[]; segments_all=[]
    for p in files:
        doc=p.stem; row=dict(document_id=doc, filename=p.name, status='ERROR')
        try:
            row['sha256']=digest(p)
            t0=time.perf_counter(); segments=engine.read_resume_segments(p); t1=time.perf_counter()
            eligible=[s for s in segments if s.get('eligible',True) and str(s.get('text','')).strip()]
            if not eligible:
                raise ValueError('No eligible text segments; check document parsing, scanned PDF or section filtering.')
            candidates=[]; ctx=[]; seg_rows=[]; seg_index_by_location={}
            for idx,s in enumerate(eligible):
                loc=s['location']; section=s['section']; text=s['text']
                if loc in seg_index_by_location:
                    raise ValueError(f'Duplicate parser location: {loc}')
                seg_index_by_location[loc]=idx
                seg_rows.append(dict(document_id=doc, segment_index=idx, location=loc, section=section,text=text))
                local_ctx=[]
                raw=engine.extract_exact_candidates(text, location=loc, section=section)
                candidates.extend(dict(r,segment_index=idx) for r in raw)
                ctx.extend(dict(r,segment_index=idx) for r in local_ctx)
            final=engine.consolidate_exact_matches(candidates); t2=time.perf_counter()
            ss=[]; ee=[]
            for item in final:
                if not item.get('skill_id') or not item.get('skill_name'):
                    raise ValueError('Accepted skill missing library ID or name')
                ss.append(dict(item,document_id=doc))
                for ev in item['evidence']:
                    ee.append(dict(ev,document_id=doc,skill_id=item['skill_id'],skill_name=item['skill_name'],segment_index=seg_index_by_location.get(ev.get('location'))))
            skills.extend(ss); evidence.extend(ee); audit.extend(dict(r,document_id=doc) for r in candidates); contexts.extend(dict(r,document_id=doc) for r in ctx); segments_all.extend(seg_rows)
            row.update(status='OK',segment_count=len(eligible),skill_count=len(final),parse_ms=round((t1-t0)*1000,3),extract_ms=round((t2-t1)*1000,3),total_ms=round((t2-t0)*1000,3),error='')
            write_csv(output/'per_resume'/f'{doc}.csv',ss,SKILLS)
            print(f'{doc}: {len(final)} skills, {row["extract_ms"]:.1f} ms')
        except Exception as e:
            row.update(status='ERROR',error=f'{type(e).__name__}: {e}')
            print(f'{doc}: ERROR {row["error"]}',file=sys.stderr)
        manifest.append(row)
    for name,rows,fields in [('manifest',manifest,MANIFEST),('skills',skills,SKILLS),('evidence',evidence,EVIDENCE),('candidate_audit',audit,AUDIT),('context_audit',contexts,AUDIT),('segments',segments_all,SEGMENTS)]:
        write_csv(output/f'{name}.csv',rows,fields)
    provenance={'experiment':'N3_SQL_V2_4B','cache':str(cache.resolve()),'cache_sha256':digest(cache),'cache_built_at':state.built_at,'matcher_rule':state.rule_version,'context_rule':None,'overlap_rule':'original limited overlap resolver','cache_rebuilt':rebuild,'active_skills':state.skill_count,'aliases':state.alias_count,'cache_load_ms':round(load_ms,3),'engine_sha256':{name:digest(snapshot/'extraction'/name) for name in ('n3_v2.py','matcher_db.py','normalization.py')},'timing_scope':'parse + exact/compact extraction + consolidation; excludes cache loading and export; one run per document'}
    (output/'provenance.json').write_text(json.dumps(provenance,indent=2),encoding='utf-8')
    errors=sum(r['status']!='OK' for r in manifest)
    print(f'Completed {len(files)-errors}/{len(files)} resumes. Output: {output}')
    if errors: raise SystemExit(1)

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--resumes',type=Path,required=True)
    ap.add_argument('--output',type=Path,default=ROOT/'evaluation/results/N3_SQL')
    ap.add_argument('--cache',type=Path,default=None)
    ap.add_argument('--rebuild-cache',action='store_true',help='Build a new baseline index from the repaired PostgreSQL database; never overwrite a cache.')
    ap.add_argument('--expected-count',type=int,default=12)
    args=ap.parse_args()
    cache=(args.cache or ROOT/'data/matcher_cache'/('n3_sql_fresh_v24b.pkl' if args.rebuild_cache else 'n3_v2_4b_fundamental_skills.pkl')).resolve()
    backups={name:ROOT/'extraction'/f'{name[:-3]}_v24b.bak' for name in ('n3_v2.py','matcher_db.py','normalization.py')}
    missing=[str(path) for path in backups.values() if not path.is_file()]
    if missing:
        raise SystemExit('Missing V2.4B backups:\n'+'\n'.join(missing))
    # Import the baseline under its original canonical package name so the
    # trusted local pickle resolves extraction.matcher_db.MatcherState correctly.
    # No production file is changed. This process must not import V2.5 first.
    if any(k=='extraction' or k.startswith('extraction.') for k in sys.modules):
        raise SystemExit('Run this script in a fresh Python process.')
    with tempfile.TemporaryDirectory(prefix='career_compass_n3_sql_') as folder:
        snapshot=Path(folder); package=snapshot/'extraction'; package.mkdir()
        (package/'__init__.py').touch()
        for name,src in backups.items():
            shutil.copy2(src,package/name)
        sys.path.insert(0,str(snapshot))
        run(args.resumes.resolve(),args.output.resolve(),cache,args.expected_count,snapshot,args.rebuild_cache)
