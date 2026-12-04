from copy import deepcopy

from tests.fixtures import FestivalCase, scenario


class TeaserTests(FestivalCase):
    def test_overlap_and_offline_replay(self):
        self.freezing()
        issue = self.issue_a()
        permit = issue['permit']['permit_id']
        alternate = self.offer(self.preview(0, 1), 'send-second', 'mobile')
        second = alternate['permit']['permit_id']
        self.mobile('/pickup', permit=alternate['permit'], proof=alternate['proof'])
        self.festival.stop_web()
        play = self.mobile('/play', session='morning', permit_id=permit, request_id='play-a')
        self.assertEqual(play['status'], 'played')
        self.assertEqual([beat['index'] for beat in play['receipt']['beats']], [0, 1])
        self.assertEqual(self.mobile('/play', session='morning', permit_id=permit, request_id='play-a'), play)
        self.assertEqual(self.mobile('/pickup', permit=issue['permit'], proof=issue['proof'])['status'], 'picked')
        self.check_problem(409, 'permit_already_played', 'mobile', '/play', session='morning', permit_id=permit, request_id='new-play')
        self.check_problem(409, 'play_request_conflict', 'mobile', '/play', session='morning', permit_id=second, request_id='play-a')
        ledger = self.mobile('/playbacks', session='morning')['receipts']
        self.assertEqual(ledger, [play['receipt']])
        self.festival.start()
        self.assertEqual(self.mobile('/report', session='morning', permit_id=permit)['outcome'], play)
        public = self.offer(self.preview(1, 3), 'web-b')
        self.assertEqual(public['status'], 'public')
        b = self.web('/public', session='morning', request_id='web-b')
        self.assertEqual(b, public)
        self.assertEqual([beat['index'] for beat in b['receipt']['beats']], [1, 2])
        union = sorted({beat['index'] for result in (play, b) for beat in result['receipt']['beats']})
        self.assertEqual(union, [0, 1, 2])
        scenario('v3', {'mobile': [0, 2], 'web': [1, 3]}, [0, 1, 2], union, 1, len(ledger),
                 ['publish/coverage.py', 'publish/offers.py', 'listen/playback.py'], '手列两个出口的原拍并集，两个相同播放请求只落一次账')

    def test_pickup_requires_issuer_copy(self):
        self.freezing()
        issue = self.issue_a(pick=False)
        permit, proof = issue['permit'], issue['proof']
        for field, value in [('session', 'evening'), ('revision', 'R2'), ('end', 3), ('frozen_id', 'another')]:
            with self.subTest(field=field):
                changed = {**proof, field: value}
                self.check_problem(409, 'pickup_binding_conflict', 'mobile', '/pickup', permit=permit, proof=changed)
        changed = deepcopy(proof)
        changed['beats'][0]['text'] = '其他声音'
        self.check_problem(409, 'pickup_binding_conflict', 'mobile', '/pickup', permit=permit, proof=changed)
        forged_permit = {**permit, 'offer_request': 'other'}
        self.check_problem(409, 'pickup_binding_conflict', 'mobile', '/pickup', permit=forged_permit, proof=proof)
        self.check_problem(409, 'permit_not_picked_up', 'mobile', '/play', session='morning', permit_id=permit['permit_id'], request_id='play-a')
        first = self.mobile('/pickup', permit=permit, proof=proof)
        self.assertEqual(first['status'], 'picked')
        self.assertEqual(self.mobile('/pickup', permit=permit, proof=proof), first)

    def test_compatible_offer_while_complement_pending(self):
        self.freezing()
        self.issue_a(pick=False)
        pending = self.offer(self.preview(2, 4), 'web-c')
        self.assertEqual(pending['status'], 'pending')
        self.check_problem(404, 'public_excerpt_not_found', 'web', '/public', session='morning', request_id='web-c')
        compatible = self.offer(self.preview(1, 3), 'web-b')
        self.assertEqual(compatible['status'], 'public')
        self.assertEqual(self.web('/public', session='morning', request_id='web-b'), compatible)
        status = self.web('/status', session='morning', request_id='web-c')
        self.assertEqual(status, pending)
        self.check_problem(404, 'offer_not_found', 'web', '/status', session='morning', request_id='missing')
        scenario('v4', {'issued': [0, 2], 'first': [2, 4], 'second': [1, 3]}, ['pending', 'public'],
                 [pending['status'], compatible['status']], 'pending', status['status'],
                 ['publish/approval.py', 'publish/issue_store.py', 'publish/offers.py'], 'C 与 A 拼齐四拍，B 与 A 的并集只含原拍 0、1、2')
