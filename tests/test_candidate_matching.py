import unittest
from services.candidate_matching import score_candidate, rank_candidates


def job(sid, kind='required'):
    return {'skill_id': sid, 'skill_name': sid, 'requirement_type': kind}


def resume(sid):
    return {'skill_id': sid, 'evidence': ['example evidence']}


class MatchingTests(unittest.TestCase):
    def test_exact_and_job_denominator(self):
        result = score_candidate([resume('a'), resume('extra')], [job('a'), job('b')])
        self.assertEqual(result['overall_coverage'], 50)
        self.assertEqual(result['required_coverage'], 50)
        self.assertEqual(result['preferred_coverage'], None)

    def test_duplicate_priority(self):
        result = score_candidate([resume('a'), resume('a')], [job('a', 'preferred'), job('a'), job('b', 'unspecified')])
        self.assertEqual(result['job_skill_count'], 2)
        self.assertEqual(result['required_coverage'], 100)
        self.assertEqual(result['overall_coverage'], 50)

    def test_zero_denominator(self):
        result = score_candidate([], [])
        self.assertIsNone(result['overall_coverage'])
        self.assertIsNone(result['required_coverage'])
        self.assertIsNone(rank_candidates([{'resume_id':'a','skills':[]}], [])[0]['rank'])

    def test_order_and_ties(self):
        req = [job('a'), job('b','preferred'), job('c','preferred')]
        candidates = [{'resume_id':'c','skills':[resume('b'),resume('c')]},
                      {'resume_id':'b','skills':[resume('a')]},
                      {'resume_id':'a','skills':[resume('a')]}]
        result = rank_candidates(candidates, req)
        self.assertEqual([r['resume_id'] for r in result], ['a','b','c'])
        self.assertEqual([r['rank'] for r in result], [1,1,3])

    def test_no_required_fallback(self):
        result = rank_candidates([{'resume_id':'a','skills':[]}, {'resume_id':'b','skills':[resume('a')]}], [job('a','preferred')])
        self.assertEqual(result[0]['resume_id'], 'b')
        self.assertIsNone(result[0]['required_coverage'])

    def test_no_resume_evidence(self):
        result = score_candidate([{'skill_id':'a'}], [job('a')])
        self.assertTrue(any('no stored resume evidence' in w for w in result['warnings']))
        self.assertEqual(result['details'][0]['status'], 'Matched')

if __name__ == '__main__':
    unittest.main()
