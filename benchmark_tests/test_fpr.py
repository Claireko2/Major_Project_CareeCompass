import unittest
from benchmarks.models import Detection, Document, Extraction
from benchmarks.evaluator import evaluate


def document(lines):
    return Document('test', 'resume', '\n'.join(r['text'] for r in lines), {'lines':lines}, '', '')


def line(n, excluded=False, expected=None):
    return {'line': n, 'text': 'sample', 'section': 'CONTACT' if excluded else 'SKILLS',
            'exclude_all': excluded, 'exhaustive': True, 'expected': expected or []}


class FPRTests(unittest.TestCase):
    def test_negative_line_rate_and_fdr_differ(self):
        doc = document([line(1,True), line(2,True), line(3,expected=[{'name':'Python'}])])
        score = evaluate(doc, Extraction([Detection('SQL',line=1), Detection('Excel',line=1), Detection('Python',line=3)]))['summary']
        self.assertEqual(score['negative_line_fp'],1)
        self.assertEqual(score['negative_line_tn'],1)
        self.assertEqual(score['negative_line_fpr'],.5)
        self.assertAlmostEqual(score['closed_world_fdr'],2/3)

    def test_no_negative_controls(self):
        score = evaluate(document([line(1)]), Extraction())['summary']
        self.assertIsNone(score['negative_line_fpr'])
        self.assertIsNone(score['closed_world_fdr'])

    def test_unlocated_withholds_rate(self):
        score = evaluate(document([line(1,True)]), Extraction([Detection('Python')]))['summary']
        self.assertIsNone(score['negative_line_fpr'])
        self.assertIsNone(score['negative_line_tn'])

    def test_all_negative_controls_pass(self):
        score = evaluate(document([line(1,True),line(2,True)]), Extraction())['summary']
        self.assertEqual(score['negative_line_fpr'],0)
        self.assertEqual(score['negative_line_tn'],2)
