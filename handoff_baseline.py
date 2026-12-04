"""Run the existing festival service with two separate V1 mobile stands."""
import argparse
import signal
from tempfile import TemporaryDirectory
from threading import Event

from listen.mobile_service import serve_mobile
from publish.web_service import serve_web
from recording.bootstrap import DEFAULT_SAMPLE
from service_support import Problem, canonical
from tests.fixtures import Festival, RunningServer, SAMPLE_BEATS


class StandPair(Festival):
    def __init__(self, directory, port=0):
        super().__init__(directory)
        self.backup = None
        self.port = port

    def stop_stand(self, side):
        if side not in ("mobile", "backup"):
            raise ValueError("expected mobile or backup")
        stand = getattr(self, side)
        if stand is not None:
            stand.stop()
            setattr(self, side, None)

    def start(self, defaults=DEFAULT_SAMPLE):
        for side in ("mobile", "backup"):
            if getattr(self, side) is None:
                server = serve_mobile(self.directory / (side + ".sqlite3"))
                setattr(self, side, RunningServer(server))
        if self.web is None:
            server = serve_web(self.directory / "web.sqlite3", port=self.port,
                               mobile_url=self.mobile.server.url, defaults=defaults)
            floor = self

            class ReadyHandler(server.RequestHandlerClass):
                def do_GET(self):
                    if self.path != "/ready":
                        self.send_error(404)
                        return
                    self.send_ready()

                def send_ready(self):
                    if floor.mobile is None or floor.backup is None:
                        self.send_error(503)
                        return
                    body = canonical({"status": "ready", "web": self.server.url,
                                      "A": floor.mobile.server.url,
                                      "B": floor.backup.server.url}).encode("ascii")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            server.RequestHandlerClass = ReadyHandler
            self.web = RunningServer(server)
        self.mobile.server.peer = self.web.server.url
        self.backup.server.peer = self.web.server.url
        self.web.server.peer = self.mobile.server.url

    def stop_web(self):
        super().stop_web()
        if self.backup is not None:
            self.backup.server.peer = None

    def stop(self):
        try:
            super().stop()
        finally:
            self.stop_stand("backup")


def observe(floor, case):
    session = "morning"
    revision = "R1"
    floor.request("web", "/freeze", session=session, revision=revision, beats=SAMPLE_BEATS)

    def offer(start, end, channel, request_id):
        proof = floor.request("web", "/preview", session=session, revision=revision,
                              start=start, end=end)
        return floor.request("web", "/offer", session=session, excerpt_id=proof["excerpt_id"],
                             channel=channel, request_id=request_id)

    issue = offer(0, 2, "mobile", "front")
    original = {"permit": issue["permit"], "proof": issue["proof"]}
    ref = {"session": session, "permit_id": issue["permit"]["permit_id"]}
    floor.request("mobile", "/pickup", **original)
    if case == "settled-copy":
        assert floor.request("mobile", "/settle", **ref)["status"] == "unused"
        assert floor.request("mobile", "/report", **ref)["status"] == "accepted"
    if case != "original":
        floor.request("backup", "/pickup", **original)
    web_status = offer(2, 4, "web", "tail")["status"]

    def play(side, request_id):
        try:
            return floor.request(side, "/play", **ref, request_id=request_id)["status"]
        except Problem as exc:
            if exc.status != 409:
                raise
            return exc.status

    if case == "copy":
        before = floor.drop_after_commit("backup", "/play", **ref, request_id="listen-b")
        assert before["status"] == "played"
        floor.reopen()
        assert floor.request("backup", "/play", **ref, request_id="listen-b") == before
        try:
            floor.request("backup", "/report", **ref)
        except Problem as exc:
            assert (exc.status, exc.code) == (409, "unverified_outcome")
        else:
            raise AssertionError("V1 should compare against the original stand")
    return {"B": play("backup", "listen-b"), "A": play("mobile", "listen-a"),
            "web_before_report": web_status}


def demo():
    cases = {
        "original": {"A": "played", "B": 409, "web_before_report": "pending"},
        "copy": {"A": "played", "B": "played", "web_before_report": "pending"},
        "settled-copy": {"A": 409, "B": "played", "web_before_report": "public"},
    }
    for case, expected in cases.items():
        with TemporaryDirectory(prefix="festival-v1-") as directory:
            floor = StandPair(directory)
            try:
                floor.start()
                actual = observe(floor, case)
                assert actual == expected, (case, actual, expected)
                print("POINTWISE_SCENARIO " + canonical({"case_id": case, "actual": actual,
                                                          "expected": expected}), flush=True)
            finally:
                floor.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("demo")
    serve = modes.add_parser("serve")
    serve.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    if args.mode == "demo":
        demo()
        return
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    with TemporaryDirectory(prefix="festival-live-") as directory:
        floor = StandPair(directory, args.port)
        try:
            floor.start()
            stop.wait()
        except KeyboardInterrupt:
            pass
        finally:
            floor.stop()


if __name__ == "__main__":
    main()
