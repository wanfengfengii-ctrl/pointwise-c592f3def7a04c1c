from tests.fixtures import FestivalCase, scenario


class PremiereTests(FestivalCase):
    def test_open_after_premiere(self):
        frozen = self.freezing()
        wrong = self.freezing(revision='R2')
        first = self.offer(self.preview(1, 3), 'web-b')
        whole = self.preview(0, 4)
        before = self.offer(whole, 'full-before')
        self.assertEqual(before['status'], 'refused')
        self.check_problem(409, 'wrong_premiere_copy', 'web', '/premiere', session='morning', frozen_id=wrong['frozen_id'])
        self.assertIsNone(self.web('/session', session='morning')['premiere_frozen_id'])
        self.assertEqual(self.offer(whole, 'wrong-copy-full')['status'], 'refused')
        premiere = self.web('/premiere', session='morning', frozen_id=frozen['frozen_id'])
        self.assertEqual(premiere['status'], 'premiered')
        self.assertEqual(self.web('/premiere', session='morning', frozen_id=frozen['frozen_id']), premiere)
        self.festival.reopen()
        after = self.offer(whole, 'full-after')
        self.assertEqual(after['status'], 'public')
        self.assertEqual(self.web('/public', session='morning', request_id='full-after'), after)
        self.assertEqual(self.offer(whole, 'full-before'), before)
        self.assertEqual(self.web('/status', session='morning', request_id='web-b'), first)
        self.freezing('evening')
        self.assertEqual(self.offer(self.preview(0, 4, 'evening'), 'full-after')['status'], 'refused')
        snapshot = self.web('/book', session='morning', book_id='premiere-book')
        entries = {receipt['offer_request']: receipt for receipt in snapshot['public']}
        self.assertEqual(entries, {'web-b': first['receipt'], 'full-after': after['receipt']})
        self.assertEqual(snapshot['pending'], [])
        indexes = [beat['index'] for beat in entries['full-after']['beats']]
        self.assertEqual(indexes, [0, 1, 2, 3])
        scenario('v7', {'whole': [0, 4], 'designated': 'R1', 'wrong': 'R2'}, ['refused', 'public'],
                 [before['status'], after['status']], [0, 1, 2, 3], indexes,
                 ['recording/premiere_copy.py', 'publish/premiere.py', 'publish/offers.py', 'reconcile/session_book.py'],
                 '登记 R1 前完整原段应拒绝，登记后新号公开四拍并入册')
