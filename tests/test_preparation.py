import json

from tests.fixtures import FestivalCase, SAMPLE_BEATS, scenario


class PreparationTests(FestivalCase):
    def test_frozen_identity_and_original_beats(self):
        frozen = self.freezing()
        self.assertEqual(frozen['length'], 4)
        self.assertEqual(self.freezing(), frozen)
        self.check_problem(400, 'noncontinuous_beats', 'web', '/freeze', session='morning', revision='bad',
                           beats=[{'index': 1, 'text': '问候'}])
        self.check_problem(409, 'frozen_revision_conflict', 'web', '/freeze', session='morning', revision='R1',
                           beats=[{'index': 0, 'text': '改词'}, *SAMPLE_BEATS[1:]])
        alternate = self.freezing(revision='R2')
        self.assertNotEqual(alternate['frozen_id'], frozen['frozen_id'])
        self.assertEqual(self.web('/session', session='morning')['premiere_revision'], 'R1')
        proof = self.preview(1, 3)
        expected = [{'index': 1, 'text': '问候'}, {'index': 2, 'text': '回声'}]
        self.assertEqual(proof['beats'], expected)
        self.assertEqual((proof['start'], proof['end'], proof['frozen_id']), (1, 3, frozen['frozen_id']))
        saved = self.web('/excerpt', session='morning', excerpt_id=proof['excerpt_id'])
        self.assertEqual(saved, proof)
        scenario('v1', {'session': 'morning', 'range': [1, 3], 'beats': SAMPLE_BEATS}, expected,
                 proof['beats'], expected, saved['beats'], ['recording/intake.py', 'extract/proofs.py', 'extract/catalog.py'],
                 '从固定交接单手选原编号 1、2，读回要求保留相同冻结号')

    def test_restart_only_seeds_missing_sessions(self):
        frozen = self.freezing()
        proof = self.preview(1, 3)
        public = self.offer(proof, 'first')
        original = self.web('/session', session='morning')
        change = self.directory / 'next-defaults.json'
        change.write_text(json.dumps({'sessions': [
            {'session': 'morning', 'premiere_revision': 'override'},
            {'session': 'matinee', 'premiere_revision': 'R3'},
        ]}), encoding='utf-8')
        self.festival.reopen(change)
        self.assertEqual(self.web('/session', session='morning'), original)
        self.assertEqual(self.web('/session', session='evening')['premiere_revision'], 'R1')
        self.assertEqual(self.web('/session', session='matinee')['premiere_revision'], 'R3')
        self.assertEqual(self.freezing(), frozen)
        self.assertEqual(self.web('/excerpt', session='morning', excerpt_id=proof['excerpt_id']), proof)
        self.assertEqual(self.web('/public', session='morning', request_id='first'), public)
        self.festival.reopen()
        self.assertEqual(self.web('/session', session='matinee')['premiere_revision'], 'R3')

    def test_reject_range_without_insert(self):
        self.freezing()
        original = self.preview(1, 3)
        before = self.web('/catalog', session='morning')
        self.assertEqual(before, {'excerpts': [original]})
        for start, end in [(3, 5), (1, 1), (-1, 2), (False, 2), (1, 2.0), (None, 2)]:
            with self.subTest(start=start, end=end):
                self.check_problem(400, 'invalid_range', 'web', '/preview', session='morning', revision='R1', start=start, end=end)
        after = self.web('/catalog', session='morning')
        self.assertEqual(after, before)
        scenario('v2', {'length': 4, 'range': [3, 5]}, {'error': 'invalid_range'}, {'error': 'invalid_range'},
                 1, len(after['excerpts']), ['extract/ranges.py', 'extract/catalog.py'], '5 大于原稿拍数 4，目录应保留原有一件')
