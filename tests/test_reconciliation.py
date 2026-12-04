from tests.fixtures import FestivalCase, scenario


class ReconciliationTests(FestivalCase):
    def test_foreign_receipt_dedupe_and_frozen_snapshot(self):
        self.freezing('morning')
        self.freezing('evening')
        morning = self.issue_a('morning')
        evening = self.issue_a('evening')
        morning_args = {'session': 'morning', 'permit_id': morning['permit']['permit_id']}
        evening_args = {'session': 'evening', 'permit_id': evening['permit']['permit_id']}
        web_receipt = self.offer(self.preview(1, 3), 'web-b')['receipt']
        self.assertEqual(self.offer(self.preview(2, 4), 'web-c')['status'], 'pending')
        old = self.web('/book', session='morning', book_id='old')
        self.assertEqual(old['public'], [web_receipt])
        self.assertEqual([(item['request_id'], item['kind']) for item in old['pending']], [('send-a', 'mobile'), ('web-c', 'offer')])
        foreign = self.mobile('/play', **evening_args, request_id='play-a')
        self.assertEqual(foreign['receipt']['beats'], morning['proof']['beats'])
        self.assertEqual(self.mobile('/report', **evening_args)['outcome'], foreign)
        self.check_problem(409, 'receipt_session_conflict', 'web', '/receipt', session='morning', receipt=foreign['receipt'])
        self.check_problem(409, 'receipt_session_conflict', 'web', '/mobile-outcome', session='morning', outcome=foreign)
        self.assertEqual(self.web('/book', session='morning', book_id='old'), old)
        before = self.web('/book', session='morning', book_id='before-local')
        self.assertEqual(before['public'], [web_receipt])
        self.assertEqual(before['pending'], old['pending'])
        real = self.mobile('/play', **morning_args, request_id='play-a')
        self.check_problem(409, 'unverified_receipt', 'web', '/receipt', session='morning', receipt=real['receipt'])
        self.assertEqual(self.mobile('/report', **morning_args)['outcome'], real)
        self.assertEqual(self.mobile('/report', **morning_args)['outcome'], real)
        accepted = self.web('/receipt', session='morning', receipt=real['receipt'])
        self.assertEqual(accepted, {'status': 'accepted', 'receipt': real['receipt']})
        changed = {**real['receipt'], 'end': 3}
        self.check_problem(409, 'receipt_origin_conflict', 'web', '/receipt', session='morning', receipt=changed)
        self.assertEqual(self.web('/status', session='morning', request_id='web-c')['status'], 'refused')
        self.festival.reopen()
        old_again = self.web('/book', session='morning', book_id='old')
        self.assertEqual(old_again, old)
        updated = self.web('/book', session='morning', book_id='new')
        receipts = {item['receipt_id']: item for item in updated['public']}
        self.assertEqual(len(updated['public']), 2)
        self.assertEqual(receipts, {web_receipt['receipt_id']: web_receipt, real['receipt']['receipt_id']: real['receipt']})
        self.assertEqual(updated['pending'], [])
        summary = {'old_public': len(old_again['public']), 'old_pending': len(old_again['pending']),
                   'new_public': len(updated['public']), 'new_pending': len(updated['pending'])}
        self.assertEqual(summary, {'old_public': 1, 'old_pending': 2, 'new_public': 2, 'new_pending': 0})
        scenario('v8', {'book_session': 'morning', 'foreign_session': 'evening', 'same_content': True},
                 ['morning'], sorted({item['session'] for item in updated['public']}),
                 {'old_public': 1, 'old_pending': 2, 'new_public': 2, 'new_pending': 0}, summary,
                 ['reconcile/provenance.py', 'reconcile/accept.py', 'reconcile/session_book.py', 'reconcile/results.py'],
                 '错场件无资格。晨场旧号冻结时只有网页 B，合法 A 补报后新号收两件且无待核')
