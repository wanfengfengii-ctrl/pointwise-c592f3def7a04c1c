import http.client
import json
import unittest
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Thread

from listen.mobile_service import serve_mobile
from publish.web_service import serve_web
from recording.bootstrap import DEFAULT_SAMPLE
from service_support import Problem, canonical, post_json

with DEFAULT_SAMPLE.open(encoding='utf-8') as _source:
    SAMPLE_BEATS = json.load(_source)['beats']


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def stop(self):
        self.server.shutdown()
        self.thread.join(timeout=5)
        self.server.server_close()
        if self.thread.is_alive():
            raise RuntimeError('HTTP fixture failed to stop')


@dataclass(frozen=True)
class DeferredPost:
    side: str
    path: str
    payload: dict

    def deliver(self, festival):
        return festival.request(self.side, self.path, **self.payload)


class Festival:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.web = None
        self.mobile = None

    def start(self, defaults=DEFAULT_SAMPLE):
        if self.mobile is None:
            self.mobile = RunningServer(serve_mobile(self.directory / 'mobile.sqlite3'))
        if self.web is None:
            self.web = RunningServer(serve_web(self.directory / 'web.sqlite3', mobile_url=self.mobile.server.url, defaults=defaults))
        self.mobile.server.peer = self.web.server.url

    def stop_web(self):
        if self.web is not None:
            self.web.stop()
            self.web = None
            if self.mobile is not None:
                self.mobile.server.peer = None

    def stop(self):
        self.stop_web()
        if self.mobile is not None:
            self.mobile.stop()
            self.mobile = None

    def reopen(self, defaults=DEFAULT_SAMPLE):
        self.stop()
        self.start(defaults)

    def request(self, side, path, **payload):
        return post_json(getattr(self, side).server.url, path, payload)

    def defer(self, side, path, **payload):
        return DeferredPost(side, path, payload)

    def drop_after_commit(self, side, path, **payload):
        target = getattr(self, side).server.url
        results = Queue()

        class DropReply(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                try:
                    results.put(post_json(target, self.path, request))
                except Exception as exc:
                    results.put(exc)
                self.close_connection = True

        relay = RunningServer(HTTPServer(('127.0.0.1', 0), DropReply))
        connection = http.client.HTTPConnection('127.0.0.1', relay.server.server_port, timeout=6)
        try:
            connection.request('POST', path, canonical(payload).encode('ascii'), {'Content-Type': 'application/json'})
            try:
                connection.getresponse()
            except http.client.RemoteDisconnected:
                observed = results.get(timeout=2)
                if isinstance(observed, Exception):
                    raise observed
                return observed
            raise AssertionError('the relay unexpectedly returned a response')
        finally:
            connection.close()
            relay.stop()


class FestivalCase(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.festival = Festival(self.directory)
        self.addCleanup(self.festival.stop)
        self.festival.start()

    def web(self, path, **payload):
        return self.festival.request('web', path, **payload)

    def mobile(self, path, **payload):
        return self.festival.request('mobile', path, **payload)

    def freezing(self, session='morning', revision='R1'):
        return self.web('/freeze', session=session, revision=revision, beats=SAMPLE_BEATS)

    def preview(self, start, end, session='morning', revision='R1'):
        return self.web('/preview', session=session, revision=revision, start=start, end=end)

    def offer(self, proof, request_id, channel='web'):
        return self.web('/offer', session=proof['session'], excerpt_id=proof['excerpt_id'], channel=channel, request_id=request_id)

    def issue_a(self, session='morning', pick=True):
        issue = self.offer(self.preview(0, 2, session), 'send-a', 'mobile')
        self.assertEqual(issue['status'], 'issued')
        if pick:
            self.assertEqual(self.mobile('/pickup', permit=issue['permit'], proof=issue['proof'])['status'], 'picked')
        return issue

    def check_problem(self, status, code, side, path, **payload):
        with self.assertRaises(Problem) as raised:
            self.festival.request(side, path, **payload)
        self.assertEqual((raised.exception.status, raised.exception.code), (status, code))


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    record = {
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)
