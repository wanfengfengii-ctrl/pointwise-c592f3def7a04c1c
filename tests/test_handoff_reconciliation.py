from tests.test_handoff_lifecycle import HandoffCase


class HandoffReconciliationTests(HandoffCase):
    def _handoff_to_b(self, issue):
        offered = self.start_handoff(issue)
        picked = self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        self.assertEqual(picked['status'], 'picked')
        return offered

    def test_pending_range_stays_held_until_b_outcome_verified(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self._handoff_to_b(issue)
        # The complementary web offer stays pending while the moved range is unresolved.
        tail = self.tail_offer()
        self.assertEqual(tail['status'], 'pending')
        # Issuer and A go down; B plays and reports to the recovered issuer.
        self.festival.stop_web()
        self.festival.stop_stand('mobile')
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(played['status'], 'played')
        self.festival.start()
        # A remains stopped; the issuer verifies B's reported outcome.
        report = self.festival.request('backup', '/report', **ref)
        self.assertEqual(report['status'], 'accepted')
        self.assertEqual(report['outcome']['receipt']['station'], 'B')
        self.assertEqual(report['outcome']['receipt']['handoff_id'], offered['handoff_id'])
        # The web tail now refuses because B's real play covers the full recording.
        refused = self.web('/status', session='morning', request_id='tail')
        self.assertEqual((refused['status'], refused['reason']), ('refused', 'full_coverage'))
        # The new book lists exactly one real play with full provenance.
        book = self.web('/book', session='morning', book_id='after-b-play')
        self.assertEqual(len(book['public']), 1)
        receipt = book['public'][0]
        self.assertEqual(receipt['station'], 'B')
        self.assertEqual(receipt['handoff_id'], offered['handoff_id'])
        self.assertEqual(receipt['permit_id'], ref['permit_id'])
        self.assertEqual([beat['index'] for beat in receipt['beats']], [0, 1])
        self.assertEqual(book['pending'], [])

    def test_unused_settlement_by_b_opens_tail_and_records_no_play(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self._handoff_to_b(issue)
        self.assertEqual(self.tail_offer()['status'], 'pending')
        # B accepts the handoff then settles the original permit as unused.
        settled = self.festival.request('backup', '/settle', **ref)
        self.assertEqual(settled['status'], 'unused')
        self.assertEqual(settled['station'], 'B')
        self.assertEqual(settled['handoff_id'], offered['handoff_id'])
        report = self.festival.request('backup', '/report', **ref)
        self.assertEqual(report['status'], 'accepted')
        public = self.web('/status', session='morning', request_id='tail')
        self.assertEqual(public['status'], 'public')
        book = self.web('/book', session='morning', book_id='after-b-unused')
        # No mobile play is recorded; only the public web receipt is present.
        self.assertEqual([item['offer_request'] for item in book['public']], ['tail'])
        self.assertEqual(book['pending'], [])
        # B cannot play after settling.
        with self.assertRaises(Exception) as raised:
            self.festival.request('backup', '/play', **ref, request_id='late-listen')
        self.assertEqual(raised.exception.status, 409)

    def test_station_exit_or_ambiguous_cancel_does_not_release_web_hold(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        self.start_handoff(issue)
        self.assertEqual(self.tail_offer()['status'], 'pending')
        # A simply going off duty must not be reported as an unused original.
        self.festival.stop_stand('mobile')
        self.assertEqual(self.web('/status', session='morning', request_id='tail')['status'], 'pending')
        self.festival.start()
        # The issuer cannot accept a fabricated unused outcome without verification.
        forged = {'status': 'unused', 'permit': issue['permit'],
                  'settlement_id': 'u-forged'}
        self.check_problem(409, 'unverified_outcome', 'web', '/mobile-outcome',
                           session='morning', outcome=forged)
        self.assertEqual(self.web('/status', session='morning', request_id='tail')['status'], 'pending')

    def test_old_book_snapshots_remain_available_by_original_id(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        self._handoff_to_b(issue)
        tail = self.tail_offer()
        self.assertEqual(tail['status'], 'pending')
        old = self.web('/book', session='morning', book_id='old-ledger')
        # Before verification the moved mobile permit is still a pending item.
        self.assertEqual([(item['request_id'], item['kind']) for item in old['pending']],
                         [('front', 'mobile'), ('tail', 'offer')])
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.festival.request('backup', '/report', **ref)
        self.assertEqual(self.web('/book', session='morning', book_id='old-ledger'), old)
        new = self.web('/book', session='morning', book_id='new-ledger')
        self.assertEqual(len(new['public']), 1)
        self.assertEqual(new['public'][0]['handoff_id'], played['receipt']['handoff_id'])
