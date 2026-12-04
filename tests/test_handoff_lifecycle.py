from tests.fixtures import FestivalCase, SAMPLE_BEATS, scenario

from handoff import current_cutoff
from service_support import Problem


class HandoffCase(FestivalCase):
    def front_issue(self, session='morning', request_id='front'):
        proof = self.preview(0, 2, session)
        issue = self.offer(proof, request_id, 'mobile')
        self.assertEqual(issue['status'], 'issued')
        picked = self.mobile('/pickup', permit=issue['permit'], proof=issue['proof'])
        self.assertEqual(picked['status'], 'picked')
        return issue

    def start_handoff(self, issue, request_id='move-front'):
        return self.mobile('/handoff/start', session=issue['permit']['session'],
                           permit_id=issue['permit']['permit_id'], request_id=request_id)

    def tail_offer(self, session='morning', request_id='tail'):
        return self.offer(self.preview(2, 4, session), request_id, 'web')


class HandoffLifecycleTests(HandoffCase):
    def test_pickup_when_issuer_and_a_down_then_b_plays_first(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        self.assertEqual(offered['status'], 'offered')
        self.assertIn('handoff_id', offered)
        handoff = offered['handoff']
        self.assertEqual(handoff['permit'], issue['permit'])
        self.assertEqual(handoff['proof'], issue['proof'])
        self.assertEqual(handoff['origin_station'], 'A')
        self.assertEqual(offered['cancel_cutoff'], current_cutoff())
        # A loses premiere qualification while the handoff is open.
        self.check_problem(409, 'handoff_pending', 'mobile', '/play', **ref, request_id='listen-a')
        # Issuer and A go down; B can still accept the handoff.
        self.festival.stop_web()
        self.festival.stop_stand('mobile')
        picked = self.festival.request('backup', '/handoff/pickup', handoff=handoff)
        self.assertEqual(picked, {'status': 'picked', 'permit_id': ref['permit_id'],
                                  'handoff_id': offered['handoff_id']})
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(played['status'], 'played')
        self.assertEqual([beat['index'] for beat in played['receipt']['beats']], [0, 1])
        self.assertEqual(played['receipt']['station'], 'B')
        self.assertEqual(played['receipt']['handoff_id'], offered['handoff_id'])
        # Lost reply: same request reclaims the same receipt after restart.
        self.festival.reopen()
        replayed = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(replayed, played)
        # A restarted with a fresh play request can only get a conflict.
        with self.assertRaises(Problem) as raised:
            self.festival.request('mobile', '/play', **ref, request_id='listen-a-2')
        self.assertEqual(raised.exception.status, 409)
        scenario('h1', {'handoff': 'front', 'down': ['web', 'A']},
                 ['picked', 'played'], [picked['status'], played['status']],
                 {'station': 'B', 'beats': [0, 1]},
                 {'station': played['receipt']['station'],
                  'beats': [beat['index'] for beat in played['receipt']['beats']]},
                 ['handoff/service.py', 'listen/playback.py'], '发行端与 A 停机时 B 凭移交件点收并首播')

    def test_b_pickup_survives_restart_and_original_arguments_reclaim(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        lost = self.festival.drop_after_commit('backup', '/handoff/pickup',
                                               handoff=offered['handoff'])
        self.assertEqual(lost['status'], 'picked')
        # Restart every stand against the same database files.
        self.festival.reopen()
        again = self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        self.assertEqual(again, lost)
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(played['receipt']['station'], 'B')
        # The same play request always returns the same receipt.
        self.assertEqual(self.festival.request('backup', '/play', **ref,
                                               request_id='listen-b'), played)
        # After B's pickup the journal is authoritative; A has lost the
        # premiere qualification and every play request is rejected.
        self.check_problem(409, 'handoff_station_conflict', 'mobile', '/play',
                           **ref, request_id='listen-b')
        self.check_problem(409, 'handoff_station_conflict', 'mobile', '/play',
                           **ref, request_id='listen-a')

    def test_ordinary_pickup_and_settle_do_not_qualify_b(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        self.check_problem(409, 'ordinary_pickup_unavailable', 'backup', '/pickup',
                           permit=issue['permit'], proof=issue['proof'])
        # B cannot close an original permit it has not accepted via handoff.
        self.check_problem(409, 'ordinary_pickup_unavailable', 'backup', '/settle', **ref)
        self.festival.stop_web()
        self.assertEqual(self.festival.request('backup', '/settle', **ref)['status'], 'pending')
        self.festival.start()
        with self.assertRaises(Problem) as raised:
            self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(raised.exception.status, 409)

    def test_start_requires_picked_unplayed_unsettled_permit(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        # Unknown permit.
        self.check_problem(404, 'permit_not_found', 'mobile', '/handoff/start',
                           session='morning', permit_id='m-unknown', request_id='move-x')
        # Once A actually plays, sign-out is refused.
        played = self.mobile('/play', **ref, request_id='listen-a')
        self.assertEqual(played['status'], 'played')
        self.check_problem(409, 'permit_already_final', 'mobile', '/handoff/start',
                           **ref, request_id='move-front')
        # An unused settlement also closes the door.
        second = self.offer(self.preview(0, 1), 'send-second', 'mobile')
        self.mobile('/pickup', permit=second['permit'], proof=second['proof'])
        second_ref = {'session': 'morning', 'permit_id': second['permit']['permit_id']}
        self.assertEqual(self.mobile('/settle', **second_ref)['status'], 'unused')
        self.check_problem(409, 'permit_already_final', 'mobile', '/handoff/start',
                           **second_ref, request_id='move-second')

    def test_one_handoff_per_permit_and_replies_are_idempotent(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        first = self.start_handoff(issue)
        # Same request returns the same signed handoff, even after restart.
        self.assertEqual(self.start_handoff(issue), first)
        self.festival.reopen()
        self.assertEqual(self.start_handoff(issue), first)
        # A different request id bound to the same permit is a conflict.
        self.check_problem(409, 'handoff_request_conflict', 'mobile', '/handoff/start',
                           **ref, request_id='other-move')
        # And reusing this request id with another permit is also a conflict.
        second = self.offer(self.preview(0, 1), 'send-second', 'mobile')
        self.mobile('/pickup', permit=second['permit'], proof=second['proof'])
        moved_second = self.mobile('/handoff/start', session='morning',
                                   permit_id=second['permit']['permit_id'],
                                   request_id='move-second')
        self.assertEqual(moved_second['status'], 'offered')
        # Same request number with a different permit is a bound-number conflict.
        self.check_problem(409, 'handoff_request_conflict', 'mobile', '/handoff/start',
                           session='morning', permit_id=second['permit']['permit_id'],
                           request_id='move-front')
        self.check_problem(409, 'handoff_request_conflict', 'mobile', '/handoff/start',
                           **ref, request_id='move-second')

    def test_tampered_cross_session_and_wrong_station_handoffs_rejected(self):
        self.freezing()
        issue = self.front_issue()
        offered = self.start_handoff(issue)
        handoff = offered['handoff']
        # A cannot pick up its own handoff.
        self.check_problem(409, 'handoff_station_conflict', 'mobile', '/handoff/pickup', handoff=handoff)
        # Tampered object fails signature verification.
        tampered = {**handoff, 'permit': {**handoff['permit'], 'end': 3}}
        self.check_problem(409, 'handoff_signature_conflict', 'backup', '/handoff/pickup', handoff=tampered)
        # Foreign session is rejected as unknown after id parsing.
        foreign = {**handoff, 'session': 'evening'}
        self.check_problem(409, 'handoff_signature_conflict', 'backup', '/handoff/pickup', handoff=foreign)
        # Malformed object.
        self.check_problem(400, 'invalid_handoff', 'backup', '/handoff/pickup', handoff=['nope'])
        # Unknown handoff id never offered to this stand.
        missing = {**handoff, 'handoff_id': 'h-does-not-exist'}
        self.check_problem(409, 'handoff_signature_conflict', 'backup', '/handoff/pickup', handoff=missing)
