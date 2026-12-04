import os
import unittest
from unittest import mock

from tests.fixtures import FestivalCase
from tests.test_handoff_lifecycle import HandoffCase


class CancelCutoffTests(HandoffCase):
    def configure_cutoff(self, cutoff):
        self.addCleanup(os.environ.pop, 'FESTIVAL_HANDOFF_CUTOFF', None)
        os.environ['FESTIVAL_HANDOFF_CUTOFF'] = cutoff
        self.assertEqual(__import__('handoff').current_cutoff(), cutoff)

    def cancel(self, issue, request_id='move-front'):
        return self.mobile('/handoff/cancel', session='morning',
                           permit_id=issue['permit']['permit_id'], request_id=request_id)

    def test_pickup_cutoff_cancel_before_b_pickup_restores_a(self):
        self.configure_cutoff('pickup')
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        # A cannot premiere while the handoff is outstanding.
        self.check_problem(409, 'handoff_pending', 'mobile', '/play', **ref, request_id='listen-a')
        cancelled = self.cancel(issue)
        self.assertEqual(cancelled, {'status': 'cancelled', 'permit_id': ref['permit_id'],
                                     'handoff_id': offered['handoff_id']})
        # Idempotent cancel with the same request number.
        self.assertEqual(self.cancel(issue), cancelled)
        # The late handoff object can no longer be picked up by B.
        self.check_problem(409, 'handoff_cancelled', 'backup', '/handoff/pickup',
                           handoff=offered['handoff'])
        # A regains the premiere qualification and plays the original permit.
        played = self.mobile('/play', **ref, request_id='listen-a')
        self.assertEqual(played['status'], 'played')
        self.assertNotIn('station', played['receipt'])
        # A second sign-out for the same permit is refused for good.
        self.check_problem(409, 'permit_already_final', 'mobile', '/handoff/start',
                           **ref, request_id='move-again')

    def test_pickup_cutoff_b_first_then_cancel_conflicts_even_with_lost_pickup_reply(self):
        self.configure_cutoff('pickup')
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        # B's pickup commits but its reply is dropped.
        lost = self.festival.drop_after_commit('backup', '/handoff/pickup',
                                               handoff=offered['handoff'])
        self.assertEqual(lost['status'], 'picked')
        # A's cancel now conflicts because the pickup durably took effect.
        self.check_problem(409, 'handoff_already_picked', 'mobile', '/handoff/cancel',
                           **ref, request_id='move-front')
        # B can reclaim the same result with the original handoff object.
        again = self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        self.assertEqual(again, lost)
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        self.assertEqual(played['status'], 'played')

    def test_offer_cutoff_closes_cancel_at_signout(self):
        self.configure_cutoff('offer')
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        self.assertEqual(offered['cancel_cutoff'], 'offer')
        # Once signed out, cancellation is past the published cutoff.
        self.check_problem(409, 'handoff_cancel_closed', 'mobile', '/handoff/cancel',
                           **ref, request_id='move-front')
        # B can still accept the outstanding handoff.
        picked = self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        self.assertEqual(picked['status'], 'picked')

    def test_offer_cutoff_cancel_unknown_request_returns_404(self):
        self.configure_cutoff('offer')
        self.freezing()
        issue = self.front_issue()
        self.start_handoff(issue)
        self.check_problem(404, 'handoff_not_found', 'mobile', '/handoff/cancel',
                           session='morning', permit_id=issue['permit']['permit_id'],
                           request_id='never-signed')

    def test_cancel_pending_202_resumes_with_original_arguments(self):
        self.configure_cutoff('pickup')
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        # Force the first cancel attempt to remain unconfirmed at the state change.
        from handoff import store as handoff_store_module
        from service_support import Problem as ServiceProblem
        real_transition = handoff_store_module.HandoffStore.transition

        def failing_transition(self, session, handoff_id, expected, new_state):
            failing_transition.calls += 1
            if failing_transition.calls == 1:
                # The journal change cannot be durably confirmed.
                raise ServiceProblem(409, 'handoff_not_available')
            return real_transition(self, session, handoff_id, expected, new_state)
        failing_transition.calls = 0

        def raw_cancel():
            import http.client
            from service_support import canonical
            connection = http.client.HTTPConnection('127.0.0.1',
                                                    self.festival.mobile.server.server_port, timeout=6)
            try:
                connection.request('POST', '/handoff/cancel',
                                   canonical({**ref, 'request_id': 'move-front'}).encode('ascii'),
                                   {'Content-Type': 'application/json'})
                response = connection.getresponse()
                import json
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        with mock.patch.object(handoff_store_module.HandoffStore, 'transition', failing_transition):
            status, body = raw_cancel()
        self.assertEqual(status, 202)
        self.assertEqual(body['status'], 'pending')
        # While ambiguous, A must not regain premiere qualification.
        self.check_problem(409, 'handoff_pending', 'mobile', '/play', **ref, request_id='listen-a')
        # Re-issuing the same request settles the result and never double-cancels.
        resumed = self.cancel(issue)
        self.assertEqual(resumed, {'status': 'cancelled', 'permit_id': ref['permit_id'],
                                   'handoff_id': offered['handoff_id']})
        # Only after the result is known does A regain playback qualification.
        played = self.mobile('/play', **ref, request_id='listen-a')
        self.assertEqual(played['status'], 'played')
        self.check_problem(409, 'handoff_cancelled', 'backup', '/handoff/pickup',
                           handoff=offered['handoff'])


if __name__ == '__main__':
    unittest.main()
