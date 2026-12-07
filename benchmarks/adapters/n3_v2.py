"""Calls Career Compass's existing application extraction service, not storage."""
import re
import json
import tempfile
from pathlib import Path
from ..models import InputDocument, Detection, Extraction


def _records(value):
    if isinstance(value, list):
        return value
    if hasattr(value, 'to_dict'):
        return value.to_dict('records')
    raise TypeError('Expected list or DataFrame of skill records')


def _line(location):
    m = re.fullmatch(r'Line\s+(\d+)', str(location or ''), flags=re.I)
    return int(m.group(1)) if m else None


def convert_result(result: dict) -> Extraction:
    """Keep actual evidence. Never infer missing line locations or raw offsets."""
    if not isinstance(result, dict) or 'skills' not in result:
        raise TypeError('Extraction service must return a dict containing skills')
    detections = []
    for skill in _records(result['skills']):
        name = str(skill.get('skill_name') or '').strip()
        if not name:
            raise ValueError('Skill record missing skill_name')
        evidence = skill.get('evidence')
        if isinstance(evidence, str):
            evidence = json.loads(evidence)
        if evidence is None or (isinstance(evidence, list) and not evidence):
            evidence = [{}]  # preserve unlocated output for separate reporting
        if not isinstance(evidence, list) or any(not isinstance(e, dict) for e in evidence):
            raise TypeError('Unsupported evidence format; update adapter, not evaluator')
        for ev in evidence:
            detections.append(Detection(
                skill_name=name, skill_id=str(skill.get('skill_id') or ''),
                line=_line(ev.get('location')), matched_term=str(ev.get('matched_term') or ''),
                evidence=str(ev.get('sentence') or ''), section=str(ev.get('section') or ''),
                coordinate=str(ev.get('span_coordinate') or ''),
                start=ev.get('match_start'), end=ev.get('match_end'),
                requirement_type=str(skill.get('requirement_type') or ''),
            ))
    return Extraction(detections, _records(result.get('ambiguous', [])))


class N3V2Adapter:
    def prepare(self):
        from services.skill_extraction import extract_resume, extract_job
        from extraction.matcher_db import get_matcher
        from extraction import n3_v2
        self.resume = extract_resume
        self.job = extract_job
        state = get_matcher()
        return {
            'implementation': 'services.skill_extraction (current checkout)',
            'matcher_rule_version': getattr(state, 'rule_version', None),
            'cache_built_at': getattr(state, 'built_at', None),
            'skill_count': getattr(state, 'skill_count', None),
            'alias_count': getattr(state, 'alias_count', None),
            'overlap_rule': getattr(n3_v2, 'OVERLAP_RULE_VERSION', None),
            'config': 'Existing runtime configuration; no filter/threshold overrides',
        }

    def extract(self, document: InputDocument) -> Extraction:
        if document.kind == 'resume':
            # Windows-safe: file is closed before the existing parser opens it.
            with tempfile.TemporaryDirectory(prefix='cc_benchmark_') as tmp:
                path = Path(tmp) / 'resume.txt'
                path.write_bytes(document.text.encode('utf-8'))
                result = self.resume(path, include_audit=False)
        elif document.kind == 'job':
            result = self.job(document.text)
        else:
            raise ValueError(document.kind)
        return convert_result(result)
