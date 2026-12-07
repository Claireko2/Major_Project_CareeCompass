"""Exact canonical skill-ID coverage for synthetic candidate comparison."""
from fractions import Fraction

PRIORITY = {"required": 3, "preferred": 2, "unspecified": 1}


def coverage(matched, total):
    return 100 * matched / total if total else None


def score_candidate(resume_skills, job_skills, sparse_threshold=5):
    """Inputs are iterable mappings from completed extraction runs.

    A missing extracted skill is not proof that a person lacks that skill.
    Sparse threshold is an illustrative review flag, not an eligibility rule.
    """
    resumes = {str(r['skill_id']): r for r in resume_skills}
    requirements = {}
    for row in job_skills:
        sid = str(row['skill_id'])
        kind = row.get('requirement_type') or 'unspecified'
        if kind not in PRIORITY:
            raise ValueError(f'Unknown requirement type: {kind}')
        if sid not in requirements or PRIORITY[kind] > PRIORITY[requirements[sid]['requirement_type']]:
            requirements[sid] = {**row, 'requirement_type': kind}

    details = []
    for sid, j in sorted(requirements.items(), key=lambda p: (-PRIORITY[p[1]['requirement_type']], p[1]['skill_name'].casefold(), p[0])):
        r = resumes.get(sid)
        details.append({
            'skill_id': sid, 'skill_name': j['skill_name'],
            'requirement_type': j['requirement_type'],
            'status': 'Matched' if r is not None else 'Not identified',
            'job_evidence': j.get('evidence_text') or '',
            'resume_evidence': '; '.join(r.get('evidence') or []) if r is not None else '',
        })
    def counts(kind=None):
        rows = [d for d in details if kind is None or d['requirement_type'] == kind]
        return sum(d['status'] == 'Matched' for d in rows), len(rows)
    m, n = counts()
    rm, rn = counts('required')
    pm, pn = counts('preferred')
    warnings = []
    if n < sparse_threshold:
        warnings.append('Few extracted job requirements; coverage may be unstable.')
    if len(resumes) < sparse_threshold:
        warnings.append('Few extracted resume skills; review the original resume.')
    if not rn:
        warnings.append('No required skills classified; required coverage is N/A.')
    if any(d['status'] == 'Matched' and not d['resume_evidence'] for d in details):
        warnings.append('Some matched IDs have no stored resume evidence.')
    return {'overall_coverage': coverage(m,n), 'required_coverage': coverage(rm,rn),
            'preferred_coverage': coverage(pm,pn), 'matched_count': m, 'job_skill_count': n,
            'required_matched': rm, 'required_count': rn, 'preferred_matched': pm,
            'preferred_count': pn, 'resume_skill_count': len(resumes), 'details': details,
            'warnings': warnings}


def rank_candidates(candidates, job_skills):
    """Sort synthetic records by required then overall evidence coverage.

    Equal scores share a rank; opaque ID determines display order only.
    No scoring when the job has zero extracted requirements.
    """
    job_skills = list(job_skills)
    results = [{**c, **score_candidate(c['skills'], job_skills)} for c in candidates]
    def score_key(r):
        return (Fraction(r['required_matched'], r['required_count']) if r['required_count'] else Fraction(-1),
                Fraction(r['matched_count'], r['job_skill_count']) if r['job_skill_count'] else Fraction(-1))
    results.sort(key=lambda r: (-score_key(r)[0], -score_key(r)[1], str(r['resume_id'])))
    previous = None
    rank = None
    for i, r in enumerate(results, 1):
        key = score_key(r)
        if key != previous:
            rank = i
        r['rank'] = rank if r['job_skill_count'] else None
        previous = key
    return results
