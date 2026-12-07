"""Line + skill identity scoring, not span-level or skill-pair matching.
Open-world annotations: unlabelled additional skills require review, not automatic FP.
Closed-world lines: all valid skills manually enumerated, so extras are FP.
"""
from collections import defaultdict
from dataclasses import asdict
from .models import Document, Extraction


def norm(s):
    # Preserve technical punctuation. No automatic synonym or semantic matching.
    return ' '.join(str(s).casefold().split())


def identity(d):
    return ('id', d.skill_id) if d.skill_id else ('name', norm(d.skill_name))


def matches(d, target):
    ids = target.get('accepted_ids', [])
    if ids:
        return bool(d.skill_id and d.skill_id in ids)
    return norm(d.skill_name) in {norm(target['name']), *(norm(n) for n in target.get('accepted_names', []))}


def ratio(n, d):
    return n / d if d else None


def evaluate(doc: Document, extraction: Extraction) -> dict:
    rows = {r['line']: r for r in doc.annotations['lines']}
    by_line = defaultdict(dict)
    unlocated = []
    for d in extraction.detections:
        if d.line not in rows:
            unlocated.append(asdict(d))
            continue
        # Same skill on one line counted once; all raw evidence exported separately.
        by_line[d.line].setdefault(identity(d), d)
    details = []
    checks = []
    tp = fn = fp = review = forbidden = 0
    closed_tp = closed_fn = closed_fp = closed_lines = 0
    negative_line_fp = negative_line_tn = 0
    for n, row in rows.items():
        predictions = list(by_line[n].values())
        expected = row.get('expected', [])
        used = set()
        line_tp = line_fn = line_fp = line_review = 0
        closed = bool(row.get('exhaustive') or row.get('exclude_all'))
        base = {'line': n, 'section': row['section'], 'occupation': row.get('occupation', ''),
                'text': row['text'], 'closed_world': closed}
        # Maximum bipartite matching avoids counting one prediction twice and
        # handles overlapping accepted aliases without greedy target ordering.
        owner = {}
        def assign(t, seen):
            for i, pred in enumerate(predictions):
                if i in seen or not matches(pred, expected[t]):
                    continue
                seen.add(i)
                if i not in owner or assign(owner[i], seen):
                    owner[i] = t
                    return True
            return False
        for t in range(len(expected)):
            assign(t, set())
        target_to_pred = {t:i for i,t in owner.items()}
        for t, target in enumerate(expected):
            i = target_to_pred.get(t)
            pred = predictions[i] if i is not None else None
            if pred is not None:
                used.add(i)
                tp += 1; line_tp += 1
            else:
                fn += 1; line_fn += 1
            details.append({**base, 'status': 'TP' if pred is not None else 'FN',
                            'expected': target['name'], 'actual': pred.skill_name if pred else '',
                            'skill_id': pred.skill_id if pred else ''})
        banned = {norm(x) for x in row.get('forbidden_names', [])}
        for i, pred in enumerate(predictions):
            if i in used:
                continue
            violation = row.get('exclude_all') or norm(pred.skill_name) in banned
            if violation or closed:
                fp += 1; line_fp += 1
                status = 'FP_FORBIDDEN' if violation else 'FP'
                forbidden += int(bool(violation))
            else:
                review += 1; line_review += 1
                status = 'REVIEW_EXTRA'
            details.append({**base, 'status': status, 'expected': '', 'actual': pred.skill_name,
                            'skill_id': pred.skill_id})
        if closed:
            closed_lines += 1
            closed_tp += line_tp; closed_fn += line_fn; closed_fp += line_fp
        # Binary unit: an explicitly excluded line. Any confirmed detection
        # is one false-positive line, regardless of how many skills it contains.
        # Forbidden-name checks on otherwise eligible lines are separate.
        if row.get('exclude_all'):
            if predictions:
                negative_line_fp += 1
            else:
                negative_line_tn += 1
        if row.get('exclude_all') or banned:
            # Unlocated outputs mean exclusion cannot be conclusively verified.
            bad = [d.skill_name for d in predictions if row.get('exclude_all') or norm(d.skill_name) in banned]
            checks.append({**base, 'check': 'exclusion / forbidden skills',
                           'status': 'FAIL' if bad else ('NOT_EVALUATED' if unlocated else 'PASS'),
                           'actual': ' | '.join(bad)})
    # A missing target with unknown provenance is not proof of an FN on that line.
    # Withhold line metrics entirely until the adapter provides locations.
    scored = not unlocated
    p = ratio(closed_tp, closed_tp + closed_fp) if scored else None
    r = ratio(closed_tp, closed_tp + closed_fn) if scored else None
    f1 = ratio(2*closed_tp, 2*closed_tp+closed_fp+closed_fn) if scored and closed_tp+closed_fn else None
    negative_line_total = negative_line_fp + negative_line_tn
    negative_line_fpr = ratio(negative_line_fp, negative_line_total) if scored else None
    fdr = ratio(closed_fp, closed_tp + closed_fp) if scored else None
    return {
        'summary': {'annotation_status': doc.annotations.get('status', 'draft'),
                    'line_metrics_valid': scored, 'target_hits': tp if scored else None,
                    'target_misses': fn if scored else None,
                    'target_recall': ratio(tp, tp+fn) if scored else None,
                    'known_false_positives': fp, 'forbidden_detections': forbidden,
                    'extras_to_review': review, 'unlocated_evidence': len(unlocated),
                    'closed_world_lines': closed_lines, 'closed_world_precision': p,
                    'closed_world_recall': r, 'closed_world_f1': f1,
                    'closed_world_fdr': fdr,
                    'negative_line_fpr': negative_line_fpr,
                    'negative_line_fp': negative_line_fp if scored else None,
                    'negative_line_tn': negative_line_tn if scored else None,
                    'negative_line_total': negative_line_total,
                    'unique_predicted_skills': len({identity(d) for d in extraction.detections}),
                    'ambiguous_candidates': len(extraction.ambiguous)},
        'details': details if scored else [{**r, 'status': 'NOT_EVALUATED_' + r['status']} for r in details],
        'checks': checks,
        'unlocated': unlocated,
        'raw_detections': [asdict(d) for d in extraction.detections],
        'ambiguous': extraction.ambiguous,
    }
