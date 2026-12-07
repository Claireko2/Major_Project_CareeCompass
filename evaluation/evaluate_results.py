"""Import original exports, prepare a single review, and score both versions."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=ROOT/'evaluation/results'
MAP_FIELDS=['document_id','original_file','sheet','skill_name_column','skill_id_column','input_verified','notes']
REVIEW_FIELDS=['document_id','origin','skill_id','skill_name','original_present','latest_present','evaluation_key','decision','library_coverage','evidence','notes']

def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def write(path,rows,fields):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction='ignore'); w.writeheader(); w.writerows(rows)

def new(path,rows,fields):
    if path.exists(): raise ValueError(f'Will not overwrite {path}. Move it aside first.')
    write(path,rows,fields)

def file_hash(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def latest_manifest(root):
    rows=read(root/'V2_5/manifest.csv')
    if not rows or any(r['status']!='OK' for r in rows): raise ValueError('Latest manifest has no documents or failed documents. Resolve before comparing.')
    ids=[r['document_id'] for r in rows]
    if len(set(ids))!=len(ids): raise ValueError('Duplicate document IDs')
    return {r['document_id']:r for r in rows}

def init(root):
    docs=latest_manifest(root)
    new(root/'original_files.csv',[dict(document_id=d,skill_name_column='skill_name',skill_id_column='skill_id',input_verified='NO') for d in docs],MAP_FIELDS)
    print('Fill original_files.csv: exact source file, sheet, skill columns, and input verification.')

def read_export(path,sheet):
    if path.suffix.lower()=='.csv':
        with path.open(encoding='utf-8-sig',newline='') as f:
            r=csv.DictReader(f); return r.fieldnames or [],list(r)
    if path.suffix.lower() in {'.xlsx','.xlsm'}:
        import pandas as pd
        if not sheet: raise ValueError(f'Specify the final accepted skills worksheet for {path.name}')
        df=pd.read_excel(path,sheet_name=sheet,dtype=str,keep_default_na=False)
        return list(df.columns),df.to_dict('records')
    raise ValueError(f'Unsupported original file: {path}')

def import_original(root,folder):
    docs=latest_manifest(root); mapping=read(root/'original_files.csv')
    if len(mapping)!=len(docs) or {r['document_id'] for r in mapping}!=set(docs): raise ValueError('Original map must have exactly one row per latest document.')
    skills=[]; manifest=[]; used=set()
    for r in mapping:
        doc=r['document_id']; raw=r['original_file'].strip()
        if not raw: raise ValueError(f'Original filename missing: {doc}')
        path=(folder/raw).resolve(); sheet=r['sheet'].strip(); namecol=r['skill_name_column'].strip(); idcol=r['skill_id_column'].strip()
        if (path,sheet) in used: raise ValueError(f'Original export reused for multiple resumes: {path}, {sheet}')
        used.add((path,sheet)); cols,data=read_export(path,sheet)
        if not namecol or namecol not in cols or (idcol and idcol not in cols): raise ValueError(f'Column mismatch for {doc}. Available: {cols}')
        if r['input_verified'].strip().upper() not in {'YES','NO'}: raise ValueError(f'{doc}: input_verified must be YES or NO')
        unique=set()
        for item in data:
            name=str(item.get(namecol,'') or '').strip(); sid=str(item.get(idcol,'') or '').strip() if idcol else ''
            if not name and not sid: continue
            if not name: raise ValueError(f'{doc}: skill row without name')
            unique.add((sid,name))
        skills.extend(dict(document_id=doc,skill_id=sid,skill_name=name) for sid,name in sorted(unique))
        manifest.append(dict(document_id=doc,filename=str(path),sheet=sheet,export_sha256=file_hash(path),skill_count=len(unique),input_verified=r['input_verified'].strip().upper(),notes=r['notes']))
    out=root/'Original_N3'; out.mkdir(parents=True,exist_ok=True)
    if (out/'skills.csv').exists() or (out/'manifest.csv').exists(): raise ValueError('Original import already exists; preserve or move it before reimporting.')
    write(out/'skills.csv',skills,['document_id','skill_id','skill_name']); write(out/'manifest.csv',manifest,list(manifest[0]))
    print(f'Imported {len(skills)} unique skill rows across {len(docs)} resumes.')

def sets(root):
    docs=latest_manifest(root); base=read(root/'Original_N3/manifest.csv')
    if len(base)!=len(docs) or {r['document_id'] for r in base}!=set(docs): raise ValueError('Original document manifest does not match latest.')
    data=[]
    for version,manifest in [('Original_N3',{r['document_id']:r for r in base}),('V2_5',docs)]:
        by=defaultdict(set)
        for r in read(root/version/'skills.csv'):
            doc=r['document_id']; name=r['skill_name'].strip(); sid=r['skill_id'].strip()
            if doc not in docs or not name: raise ValueError(f'Invalid skill row: {r}')
            by[doc].add((sid,name))
        for doc in docs:
            if len(by[doc])!=int(manifest[doc]['skill_count']): raise ValueError(f'{version}: count mismatch for {doc}')
        data.append(by)
    return docs,base,*data

def prepare(root):
    docs,base,old,latest=sets(root); rows=[]; summary=[]
    for doc in docs:
        for sid,name in sorted(old[doc]|latest[doc]):
            pair=(sid,name); a=pair in old[doc]; b=pair in latest[doc]
            # Name/ID pairs are provisional; review can merge genuinely equivalent identities.
            key=f'id:{sid}' if sid else f'name:{name.casefold()}'
            rows.append(dict(document_id=doc,origin='EXTRACTED',skill_id=sid,skill_name=name,original_present=int(a),latest_present=int(b),evaluation_key=key))
        summary.append(dict(document_id=doc,original_rows=len(old[doc]),latest_rows=len(latest[doc]),unchanged_pairs=len(old[doc]&latest[doc]),added_pairs=len(latest[doc]-old[doc]),removed_pairs=len(old[doc]-latest[doc])))
    out=root/'comparison'
    if any((out/f).exists() for f in ['review.csv','review_completion.csv','raw_comparison.csv']): raise ValueError('Review already exists; will not overwrite your annotations.')
    write(out/'review.csv',rows,REVIEW_FIELDS)
    write(out/'review_completion.csv',[dict(document_id=d,review_complete='NO',notes='') for d in docs],['document_id','review_complete','notes'])
    write(out/'raw_comparison.csv',summary,list(summary[0]))
    print(f'Prepared {len(rows)} union rows. Raw changes are not accuracy metrics. Review identities and add missed-by-both skills.')

def metric(tp,fp,fn):
    return {'tp':tp,'fp':fp,'fn':fn,'precision':tp/(tp+fp) if tp+fp else None,'recall':tp/(tp+fn) if tp+fn else None,'f1':2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None}

def score(root):
    docs,base,old,latest=sets(root); out=root/'comparison'; review=read(out/'review.csv'); completed=read(out/'review_completion.csv')
    if len(completed)!=len(docs) or {r['document_id'] for r in completed}!=set(docs): raise ValueError('Review completion manifest mismatch')
    complete={r['document_id'] for r in completed if r['review_complete'].strip().upper()=='YES'}
    if not complete: raise ValueError('No completed reviews. Mark YES only after reviewing full resume for missed skills.')
    reviewed=defaultdict(dict); truth=defaultdict(set); coverage=defaultdict(dict); pred=defaultdict(lambda:defaultdict(set)); decisions=defaultdict(dict)
    for r in review:
        d=r['document_id']; origin=r['origin'].strip().upper()
        if d not in docs: raise ValueError(f'Unknown review document: {d}')
        if d not in complete: continue
        key=r['evaluation_key'].strip(); dec=r['decision'].strip().upper(); cov=r['library_coverage'].strip().upper()
        if not key or dec not in {'KEEP','REJECT'}: raise ValueError(f'Unreviewed row: {d} {r["skill_name"]}')
        if key in decisions[d] and decisions[d][key]!=dec: raise ValueError(f'Conflicting decisions for {d} {key}; use distinct keys for distinct concepts.')
        decisions[d][key]=dec
        if origin=='EXTRACTED':
            pair=(r['skill_id'].strip(),r['skill_name'].strip())
            if pair in reviewed[d] or pair not in old[d]|latest[d]: raise ValueError(f'Duplicate/unknown extracted review row: {d} {pair}')
            reviewed[d][pair]=key
            if pair in old[d]: pred[d]['Original_N3'].add(key)
            if pair in latest[d]: pred[d]['V2_5'].add(key)
        elif origin=='MANUAL':
            if dec!='KEEP' or not r['skill_name'].strip(): raise ValueError('Manual rows must describe expected skills and be KEEP')
        else: raise ValueError(f'Invalid origin: {origin}')
        if dec=='KEEP':
            if cov not in {'IN_LIBRARY','OUT_OF_LIBRARY','UNKNOWN'} or not r['evidence'].strip(): raise ValueError(f'KEEP needs evidence and coverage status: {d} {r["skill_name"]}')
            if key in coverage[d] and coverage[d][key]!=cov: raise ValueError(f'Conflicting library coverage: {d} {key}')
            coverage[d][key]=cov; truth[d].add(key)
    results=[]; errors=[]
    for d in sorted(complete):
        if set(reviewed[d])!=old[d]|latest[d]: raise ValueError(f'{d}: extracted review rows missing or altered')
        if not truth[d]: print(f'WARNING: zero expected skills for {d}')
        for v in ['Original_N3','V2_5']:
            p=pred[d][v]; t=truth[d]; tp=p&t; fp=p-t; fn=t-p
            known={k for k in t if coverage[d][k]=='IN_LIBRARY'}; unknown={k for k in t if coverage[d][k]=='UNKNOWN'}
            results.append(dict(document_id=d,version=v,expected=len(t),extracted=len(p),**metric(len(tp),len(fp),len(fn)),in_library_expected=len(known),unknown_coverage=len(unknown),in_library_recall=len(p&known)/len(known) if known and not unknown else None,library_coverage=len(known)/len(t) if t and not unknown else None))
            for label,items in [('TP',tp),('FP',fp),('FN',fn)]:
                errors.extend(dict(document_id=d,version=v,result=label,evaluation_key=k) for k in sorted(items))
    summary=[]
    for v in ['Original_N3','V2_5']:
        group=[r for r in results if r['version']==v]; totals=[sum(r[k] for r in group) for k in ['tp','fp','fn']]
        micro=metric(*totals); summary.append(dict(version=v,aggregation='micro',documents=len(group),**micro))
        macro={k:mean(vals) if (vals:=[r[k] for r in group if r[k] is not None]) else None for k in ['precision','recall','f1']}
        summary.append(dict(version=v,aggregation='macro',documents=len(group),tp='',fp='',fn='',**macro))
    write(out/'metrics_by_resume.csv',results,list(results[0])); write(out/'metrics_summary.csv',summary,list(summary[0])); write(out/'skill_outcomes.csv',errors,['document_id','version','result','evaluation_key'])
    unverified=[r['document_id'] for r in base if r['document_id'] in complete and r['input_verified']!='YES']
    (out/'evaluation_notes.json').write_text(json.dumps({'reviewed_documents':sorted(complete),'total_documents':len(docs),'unverified_original_inputs':unverified,'metric_scale':'0 to 1','macro_undefined_policy':'exclude undefined per-document metric from that mean','comparison_scope':'combined changes to extraction and library; not an ablation','runtime':'latest only; original timing not supplied or fabricated','ground_truth':'reviewed concept identities, including manually added missed-by-both skills'},indent=2),encoding='utf-8')
    for r in summary: print(r)
    print(f'Scored {len(complete)}/{len(docs)} documents. Unverified baseline inputs: {len(unverified)}.')

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('--results',type=Path,default=DEFAULT)
    sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('init'); im=sub.add_parser('import-original'); im.add_argument('--original-folder',type=Path,required=True)
    sub.add_parser('prepare'); sub.add_parser('score')
    a=ap.parse_args()
    try:
        if a.command=='init': init(a.results)
        elif a.command=='import-original': import_original(a.results,a.original_folder)
        elif a.command=='prepare': prepare(a.results)
        else: score(a.results)
    except (ValueError,FileNotFoundError,KeyError) as e: raise SystemExit(str(e))
