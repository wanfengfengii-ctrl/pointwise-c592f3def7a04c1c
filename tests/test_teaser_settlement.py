from tests.fixtures import FestivalCase, scenario


class SettlementTests(FestivalCase):
    def test_played_reply_lost(self):
        self.freezing()
        issued = self.issue_a()
        permit_id = issued['permit']['permit_id']
        play_request = {'session': 'morning', 'permit_id': permit_id, 'request_id': 'play-a'}
        settlement_request = {'session': 'morning', 'permit_id': permit_id}
        self.festival.stop_web()
        lost = self.festival.drop_after_commit('mobile', '/play', **play_request)
        self.assertEqual(lost['status'], 'played')
        self.assertEqual([beat['index'] for beat in lost['receipt']['beats']], [0, 1])
        self.assertEqual(self.mobile('/playbacks', session='morning')['receipts'], [lost['receipt']])
        self.festival.start()
        pending = self.offer(self.preview(2, 4), 'web-c')
        self.assertEqual(pending['status'], 'pending')
        self.check_problem(404, 'public_excerpt_not_found', 'web', '/public', session='morning', request_id='web-c')
        b = self.offer(self.preview(1, 3), 'web-b')
        self.assertEqual(b['status'], 'public')
        self.festival.reopen()
        self.assertEqual(self.web('/status', session='morning', request_id='web-c'), pending)
        self.assertEqual(self.mobile('/settle', **settlement_request), lost)
        acknowledged = self.mobile('/report', **settlement_request)
        self.assertEqual(acknowledged, {'status': 'accepted', 'outcome': lost})
        refused = self.web('/status', session='morning', request_id='web-c')
        self.assertEqual((refused['status'], refused['reason']), ('refused', 'full_coverage'))
        self.assertEqual(self.mobile('/play', **play_request), lost)
        web_public = self.web('/public', session='morning', request_id='web-b')
        self.assertEqual(web_public, b)
        self.check_problem(404, 'public_excerpt_not_found', 'web', '/public', session='morning', request_id='web-c')
        self.check_problem(409, 'offer_request_conflict', 'web', '/offer', session='morning', request_id='web-c',
                           excerpt_id=b['excerpt_id'], channel='web')
        actual_mobile = self.mobile('/playbacks', session='morning')['receipts']
        self.assertEqual(actual_mobile, [lost['receipt']])
        union = sorted({beat['index'] for receipt in [web_public['receipt'], *actual_mobile] for beat in receipt['beats']})
        self.assertEqual(union, [0, 1, 2])
        scenario('v5', {'A': [0, 2], 'B': [1, 3], 'C': [2, 4], 'mobile_reply': 'dropped_after_play'},
                 ['pending', 'public', 'refused'], [pending['status'], b['status'], refused['status']],
                 {'covered': [0, 1, 2], 'plays': 1}, {'covered': union, 'plays': len(actual_mobile)},
                 ['listen/playback.py', 'listen/settlement.py', 'publish/offers.py', 'reconcile/provenance.py'],
                 'A 和 B 可共同公开原拍 0、1、2；已播 A 与 C 会公开四拍')

    def test_late_play_after_unused(self):
        self.freezing()
        issue = self.issue_a()
        permit_id = issue['permit']['permit_id']
        settlement_request = {'session': 'morning', 'permit_id': permit_id}
        old_play = self.festival.defer('mobile', '/play', **settlement_request, request_id='play-a')
        c = self.preview(2, 4)
        pending = self.offer(c, 'web-c')
        self.assertEqual(pending['status'], 'pending')
        self.assertEqual(self.mobile('/outcome', **settlement_request)['status'], 'pending')
        self.assertEqual(self.mobile('/report', **settlement_request)['status'], 'pending')
        settled = self.festival.drop_after_commit('mobile', '/settle', **settlement_request)
        self.assertEqual(settled['status'], 'unused')
        self.assertEqual(settled['permit'], issue['permit'])
        self.assertEqual(self.web('/status', session='morning', request_id='web-c'), pending)
        self.festival.reopen()
        self.assertEqual(self.mobile('/settle', **settlement_request), settled)
        self.assertEqual(self.mobile('/report', **settlement_request)['outcome'], settled)
        public = self.web('/status', session='morning', request_id='web-c')
        self.assertEqual(public['status'], 'public')
        self.festival.reopen()
        with self.assertRaisesRegex(Exception, '^permit_settled_unused$') as late:
            old_play.deliver(self.festival)
        self.assertEqual(late.exception.status, 409)
        self.assertEqual(self.mobile('/settle', **settlement_request), settled)
        self.assertEqual(self.mobile('/report', **settlement_request), {'status': 'accepted', 'outcome': settled})
        self.assertEqual(self.web('/status', session='morning', request_id='send-a')['outcome'], settled)
        visible = self.web('/public', session='morning', request_id='web-c')
        self.assertEqual(visible, public)
        self.assertEqual(self.offer(c, 'web-c'), public)
        self.check_problem(409, 'offer_request_conflict', 'web', '/offer', session='morning', request_id='web-c',
                           excerpt_id=issue['excerpt_id'], channel='web')
        playbacks = self.mobile('/playbacks', session='morning')['receipts']
        self.assertEqual(playbacks, [])
        book = self.web('/book', session='morning', book_id='after-unused')
        self.assertEqual(book['public'], [visible['receipt']])
        self.assertEqual(book['pending'], [])
        indexes = [beat['index'] for beat in visible['receipt']['beats']]
        self.assertEqual(indexes, [2, 3])
        scenario('v6', {'A': [0, 2], 'C': [2, 4], 'held': 'first_play', 'restart': ['web', 'mobile']},
                 ['pending', 'unused', 'public', 'permit_settled_unused'],
                 [pending['status'], settled['status'], visible['status'], late.exception.code],
                 {'covered': [2, 3], 'plays': 0}, {'covered': indexes, 'plays': len(playbacks)},
                 ['listen/local_store.py', 'listen/settlement.py', 'listen/playback.py', 'publish/offers.py'],
                 '未播停用后只允许 C 的原拍 2、3；重开与迟到投递都不新增播出')

    def test_settle_before_pickup_and_unknown_permit(self):
        self.freezing()
        issue = self.issue_a(pick=False)
        permit_id = issue['permit']['permit_id']
        args = {'session': 'morning', 'permit_id': permit_id}
        self.festival.stop_web()
        self.assertEqual(self.mobile('/settle', **args)['status'], 'pending')
        self.festival.start()
        self.assertEqual(self.mobile('/settle', session='morning', permit_id='unknown')['status'], 'pending')
        settled = self.mobile('/settle', **args)
        self.assertEqual(settled['status'], 'unused')
        self.festival.reopen()
        self.check_problem(409, 'permit_settled_unused', 'mobile', '/pickup', permit=issue['permit'], proof=issue['proof'])
        self.check_problem(409, 'permit_settled_unused', 'mobile', '/play', **args, request_id='play-a')
        self.assertEqual(self.mobile('/outcome', **args), settled)
        self.assertEqual(self.mobile('/playbacks', session='morning')['receipts'], [])
