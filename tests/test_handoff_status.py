from tests.test_handoff_lifecycle import HandoffCase


class HandoffStatusAndFaultTests(HandoffCase):
    def test_status_reports_facts_without_playing(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        # Unknown to both stands is a 404.
        self.check_problem(404, 'handoff_not_found', 'mobile', '/handoff/status',
                           session='morning', permit_id='m-unknown')
        # Before any handoff, A sees the local picked phase.
        before = self.mobile('/handoff/status', **ref)
        self.assertEqual(before['station'], 'A')
        self.assertEqual(before['local_phase'], 'picked')
        offered = self.start_handoff(issue)
        open_status = self.mobile('/handoff/status', **ref)
        self.assertEqual(open_status['handoff_state'], 'offered')
        self.assertEqual(open_status['handoff_id'], offered['handoff_id'])
        # B sees the offered fact through the shared journal before pickup.
        b_status = self.festival.request('backup', '/handoff/status', **ref)
        self.assertEqual(b_status['station'], 'B')
        self.assertEqual(b_status['handoff_state'], 'offered')
        self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        picked_status = self.festival.request('backup', '/handoff/status', **ref)
        self.assertEqual(picked_status['handoff_state'], 'picked')
        self.assertEqual(picked_status['local_phase'], 'picked')
        # A query never creates a playback.
        self.assertEqual(self.mobile('/playbacks', session='morning')['receipts'], [])

    def test_status_surfaces_terminal_fact_after_b_play(self):
        self.freezing()
        issue = self.front_issue()
        ref = {'session': 'morning', 'permit_id': issue['permit']['permit_id']}
        offered = self.start_handoff(issue)
        self.festival.request('backup', '/handoff/pickup', handoff=offered['handoff'])
        played = self.festival.request('backup', '/play', **ref, request_id='listen-b')
        status = self.festival.request('backup', '/handoff/status', **ref)
        self.assertEqual(status['local_phase'], 'played')
        self.assertEqual(status['terminal']['status'], 'played')
        self.assertEqual(status['terminal'], played)

    def test_cross_permit_handoff_object_cannot_qualify_either_permit(self):
        self.freezing()
        first = self.front_issue('morning', 'front')
        second_issue = self.offer(self.preview(0, 1), 'send-second', 'mobile')
        self.mobile('/pickup', permit=second_issue['permit'], proof=second_issue['proof'])
        first_ref = {'session': 'morning', 'permit_id': first['permit']['permit_id']}
        second_ref = {'session': 'morning', 'permit_id': second_issue['permit']['permit_id']}
        first_handoff = self.start_handoff(first, 'move-first')
        second_handoff = self.start_handoff(second_issue, 'move-second')
        # A valid object from a different permit cannot be replayed against this one.
        foreign = second_handoff['handoff']
        self.check_problem(409, 'handoff_signature_conflict', 'backup', '/handoff/pickup',
                           handoff={**foreign, 'permit_id': first_ref['permit_id']})
        # The genuine first handoff still works and does not touch the second permit.
        picked = self.festival.request('backup', '/handoff/pickup', handoff=first_handoff['handoff'])
        self.assertEqual(picked['permit_id'], first_ref['permit_id'])
        # Neither permit gains a play from the cross-piece attempt.
        self.assertEqual(self.mobile('/playbacks', session='morning')['receipts'], [])
        self.assertEqual(self.festival.request('backup', '/playbacks', session='morning')['receipts'], [])

    def test_invalid_fields_return_400(self):
        self.freezing()
        issue = self.front_issue()
        bad_permit = {'session': 'morning', 'permit_id': 'bad id!', 'request_id': 'move-front'}
        self.check_problem(400, 'invalid_permit_id', 'mobile', '/handoff/start', **bad_permit)
        self.check_problem(400, 'invalid_handoff', 'backup', '/handoff/pickup', handoff='nope')
        self.check_problem(400, 'invalid_session', 'mobile', '/handoff/status',
                           session='bad session', permit_id=issue['permit']['permit_id'])

    def test_unknown_session_and_route_handling(self):
        self.freezing()
        # A session the issuer never configured is a 404 at the entry surface.
        self.check_problem(404, 'session_not_found', 'web', '/status',
                           session='matinee', request_id='front')
        # Unknown handoff route on a stand.
        self.check_problem(404, 'route_not_found', 'mobile', '/handoff/nope',
                           session='morning', permit_id='x')
