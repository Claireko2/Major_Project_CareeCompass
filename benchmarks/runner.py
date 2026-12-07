"""Local runner. A fresh adapter per algorithm; no dependency on Streamlit."""
from datetime import datetime, timezone
from time import perf_counter
from pathlib import Path
import subprocess
import uuid
import json
import argparse
from .models import InputDocument
from .dataset import load_suite
from .evaluator import evaluate
from .registry import REGISTRY


def git_revision():
    try:
        root = Path(__file__).resolve().parents[1]
        commit = subprocess.check_output(['git','rev-parse','HEAD'], cwd=root, stderr=subprocess.DEVNULL, text=True).strip()
        dirty = bool(subprocess.check_output(['git','status','--porcelain'], cwd=root, stderr=subprocess.DEVNULL, text=True).strip())
        return {'commit': commit, 'working_tree_dirty': dirty}
    except (OSError, subprocess.SubprocessError):
        return {'commit': None, 'working_tree_dirty': None}


def run_benchmarks(version, algorithms, kinds=('resume','job'), repetitions=1, library_version='', on_progress=None):
    if not 1 <= repetitions <= 10:
        raise ValueError('Repetitions must be 1–10')
    if not algorithms or len(set(algorithms)) != len(algorithms) or any(a not in REGISTRY for a in algorithms):
        raise ValueError('Select valid unique algorithms')
    docs = [d for d in load_suite(version) if d.kind in kinds]
    if not docs:
        raise ValueError('No matching benchmark documents')
    report = {'run_id': str(uuid.uuid4()), 'started_at': datetime.now(timezone.utc).isoformat(),
              'dataset_version': version, 'library_version_user_supplied': library_version or 'not recorded',
              'git': git_revision(), 'runs': [], 'errors': [], 'algorithms': {}}
    total = len(docs)*len(algorithms)*repetitions
    done = 0
    for name in algorithms:
        try:
            started = perf_counter()
            adapter = REGISTRY[name]()
            config = adapter.prepare()
            report['algorithms'][name] = {'prepare_seconds': round(perf_counter()-started, 6), 'config': config}
        except Exception as exc:
            report['errors'].append({'algorithm': name, 'stage':'prepare', 'error': f'{type(exc).__name__}: {exc}'})
            done += len(docs)*repetitions
            if on_progress: on_progress(done,total,f'{name}: initialization failed')
            continue
        for doc in docs:
            for repeat in range(1, repetitions+1):
                meta = {'algorithm': name,'document_id': doc.id,'document_type': doc.kind,'repeat': repeat,
                        'text_sha256': doc.sha256,'annotation_sha256': doc.annotation_sha256}
                try:
                    # The adapter has no access to expected outputs through this object.
                    started = perf_counter()
                    extraction = adapter.extract(InputDocument(doc.id, doc.kind, doc.text))
                    elapsed = perf_counter()-started
                    evaluated = evaluate(doc, extraction)
                    report['runs'].append({**meta, 'seconds': round(elapsed,6), **evaluated,
                                           'extraction_metadata': extraction.metadata})
                except Exception as exc:
                    report['errors'].append({**meta, 'stage':'extract/evaluate', 'error': f'{type(exc).__name__}: {exc}'})
                done += 1
                if on_progress: on_progress(done,total,f'{name} / {doc.id} / repetition {repeat}')
    report['finished_at'] = datetime.now(timezone.utc).isoformat()
    return report


def summary_rows(report):
    return [{'algorithm': r['algorithm'], 'document': r['document_id'], 'repeat': r['repeat'],
             'seconds': r['seconds'], **r['summary']} for r in report['runs']]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', default='v1')
    parser.add_argument('--algorithm', choices=list(REGISTRY), action='append')
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--library-version', default='')
    parser.add_argument('--output', default='benchmark_results.json')
    args = parser.parse_args()
    report = run_benchmarks(args.version,args.algorithm or list(REGISTRY),repetitions=args.repeat,
                            library_version=args.library_version, on_progress=lambda d,t,m: print(f'{d}/{t} {m}'))
    Path(args.output).write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    print(f"Saved {len(report['runs'])} successful runs; {len(report['errors'])} errors to {args.output}")
    return 1 if report['errors'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
