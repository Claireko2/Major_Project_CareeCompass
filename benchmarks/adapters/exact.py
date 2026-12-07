"""Canonical-name baseline using the SAME existing library cache.
No alias/semantic/context filtering. No ground truth is used to build vocabulary.
FlashText longest keyword behavior; normalized-line offsets, not raw offsets.
"""
from ..models import InputDocument, Detection, Extraction


class ExactCanonicalAdapter:
    def prepare(self):
        from flashtext import KeywordProcessor
        from extraction.matcher_db import get_matcher
        from extraction.normalization import normalize_text
        state = get_matcher()
        self.normalize = normalize_text
        self.processor = KeywordProcessor(case_sensitive=True)
        self.mapping = {}
        for term, ids in state.canonical_term_to_ids.items():
            term = str(term).strip()
            if not term:
                continue
            ids = sorted(str(i) for i in ids)
            if not ids:
                continue
            self.mapping[term] = ids
            self.processor.add_keyword(term, term)
        self.lookup = state.skill_lookup
        return {'implementation': 'FlashText canonical-only / all input lines',
                'canonical_terms': len(self.mapping),
                'matcher_rule_version': getattr(state, 'rule_version', None),
                'cache_built_at': getattr(state, 'built_at', None),
                'skill_count': getattr(state, 'skill_count', None),
                'ambiguous_policy': 'defer multi-ID canonical terms'}

    def extract(self, document: InputDocument) -> Extraction:
        result = Extraction()
        for line_number, raw in enumerate(document.text.splitlines(), 1):
            normalized = self.normalize(raw)
            for term, start, end in self.processor.extract_keywords(normalized, span_info=True):
                ids = self.mapping[term]
                if len(ids) != 1:
                    result.ambiguous.append({'matched_term': term, 'location': f'Line {line_number}',
                                             'candidate_skill_ids': ids})
                    continue
                info = self.lookup[ids[0]]
                result.detections.append(Detection(
                    skill_name=info['skill_name'], skill_id=ids[0], line=line_number,
                    matched_term=term, evidence=raw, coordinate='NORMALIZED_LINE',
                    start=start, end=end,
                ))
        return result
