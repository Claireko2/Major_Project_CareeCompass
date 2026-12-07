import unittest
from unittest.mock import patch
from benchmarks.models import Detection, Extraction
from benchmarks.dataset import load_suite
from benchmarks.evaluator import evaluate
from benchmarks.adapters.n3_v2 import convert_result
from benchmarks.runner import run_benchmarks


class FakeAdapter:
    def prepare(self): return {'test': True}
    def extract(self, doc):
        assert not hasattr(doc, 'annotations')
        return Extraction([Detection('Python',line=11)])


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.resume, self.job = load_suite('v1')

    def test_known_targets_duplicates_and_excluded_line(self):
        gold = self.resume.annotations['lines']
        skills = next(r['line'] for r in gold if r['text'].startswith('SQL, Python'))
        url = next(r['line'] for r in gold if 'linkedin' in r['text'])
        result = evaluate(self.resume, Extraction([
            Detection('Python','x',skills), Detection('Python','x',skills),
            Detection('Python','x',url),
        ]))
        self.assertEqual(result['summary']['target_hits'],1)
        self.assertEqual(result['summary']['forbidden_detections'],1)
        self.assertEqual(result['summary']['known_false_positives'],1)
        self.assertEqual(len(result['raw_detections']),3)

    def test_unknown_extra_not_false_positive(self):
        line=next(r['line'] for r in self.resume.annotations['lines'] if r['section']=='SUMMARY' and not r['exclude_all'])
        result=evaluate(self.resume,Extraction([Detection('Unreviewed skill',line=line)]))
        self.assertEqual(result['summary']['extras_to_review'],1)
        self.assertEqual(result['summary']['known_false_positives'],0)

    def test_unlocated_withholds_metrics(self):
        result=evaluate(self.resume,Extraction([Detection('Python')]))
        self.assertIsNone(result['summary']['target_recall'])
        self.assertFalse(result['summary']['line_metrics_valid'])
        self.assertTrue(all(c['status']=='NOT_EVALUATED' for c in result['checks']))

    def test_n3_converter_preserves_coordinate_and_location(self):
        raw={'skills':[{'skill_name':'Python','skill_id':'key','evidence':[{'location':'Line 11','sentence':'Python','span_coordinate':'NORMALIZED_SENTENCE','match_start':0,'match_end':6}]}], 'ambiguous':[]}
        row=convert_result(raw).detections[0]
        self.assertEqual((row.line,row.coordinate,row.skill_id),(11,'NORMALIZED_SENTENCE','key'))

    def test_runner_repeats_and_hides_annotations(self):
        with patch.dict('benchmarks.runner.REGISTRY',{'Fake':FakeAdapter},clear=True):
            report=run_benchmarks('v1',['Fake'],repetitions=2)
        self.assertEqual(len(report['runs']),4)
        self.assertFalse(report['errors'])

    def test_runner_surfaces_initialization_errors(self):
        class Broken(FakeAdapter):
            def prepare(self): raise RuntimeError('cache missing')
        with patch.dict('benchmarks.runner.REGISTRY',{'Broken':Broken},clear=True):
            report=run_benchmarks('v1',['Broken'])
        self.assertFalse(report['runs'])
        self.assertEqual(report['errors'][0]['stage'],'prepare')

if __name__=='__main__': unittest.main()
