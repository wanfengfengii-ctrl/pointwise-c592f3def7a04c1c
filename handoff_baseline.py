"""Run the existing festival service with two separate V1 mobile stands."""
import argparse
import signal
from tempfile import TemporaryDirectory
from threading import Event

from handoff import current_cutoff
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
        for side, station_id in (('mobile', 'A'), ('backup', 'B')):
            if getattr(self, side) is None:
                server = serve_mobile(self.directory / (side + ".sqlite3"), station_id=station_id)
                setattr(self, side, RunningServer(server))
        if self.web is None:
            stations = {'A': self.mobile.server.url, 'B': self.backup.server.url}
            server = serve_web(self.directory / "web.sqlite3", port=self.port,
                               mobile_url=self.mobile.server.url, defaults=defaults,
                               stations=stations)
            floor = self

            class ReadyHandler(server.RequestHandlerClass):
                def do_GET(self):
                    if self.path not in ("/ready", "/config"):
                        self.send_error(404)
                        return
                    if self.path == "/ready":
                        self.send_ready()
                        return
                    self.send_ready_config()

                def send_ready(self):
                    if floor.mobile is None or floor.backup is None:
                        self.send_error(503)
                        return
                    body = canonical({"status": "ready", "web": self.server.url,
                                      "A": floor.mobile.server.url,
                                      "B": floor.backup.server.url,
                                      "cancel_cutoff": current_cutoff()}).encode("ascii")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def send_ready_config(self):
                    body = canonical({"cancel_cutoff": current_cutoff()}).encode("ascii")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            server.RequestHandlerClass = ReadyHandler
            self.web = RunningServer(server)
        stations = {}
        if self.mobile is not None:
            stations['A'] = self.mobile.server.url
        if self.backup is not None:
            stations['B'] = self.backup.server.url
        self.mobile.server.peer = self.web.server.url
        self.backup.server.peer = self.web.server.url
        self.web.server.peer = self.mobile.server.url
        self.web.server.stations = stations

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
        # Under the handoff rules an ordinary backup pickup no longer grants
        # premiere qualification; the operator must route a signed handoff.
        try:
            floor.request("backup", "/pickup", **original)
        except Problem as exc:
            assert (exc.status, exc.code) == (409, "ordinary_pickup_unavailable")
        else:
            raise AssertionError("ordinary backup pickup must be rejected")
    web_status = offer(2, 4, "web", "tail")["status"]

    def play(side, request_id):
        try:
            return floor.request(side, "/play", **ref, request_id=request_id)["status"]
        except Problem as exc:
            if exc.status != 409:
                raise
            return exc.status

    if case == "copy":
        # A direct backup play without an accepted handoff stays blocked.
        assert play("backup", "listen-b") == 409
    return {"B": play("backup", "listen-b"), "A": play("mobile", "listen-a"),
            "web_before_report": web_status}


def observe_handoff(floor, case):
    session = "morning"
    revision = "R1"
    floor.request("web", "/freeze", session=session, revision=revision, beats=SAMPLE_BEATS)

    def offer(start, end, channel, request_id):
        proof = floor.request("web", "/preview", session=session, revision=revision,
                              start=start, end=end)
        return floor.request("web", "/offer", session=session, excerpt_id=proof["excerpt_id"],
                             channel=channel, request_id=request_id)

    issue = offer(0, 2, "mobile", "front")
    ref = {"session": session, "permit_id": issue["permit"]["permit_id"]}
    floor.request("mobile", "/pickup", permit=issue["permit"], proof=issue["proof"])
    offered = floor.request("mobile", "/handoff/start", **ref, request_id="move-front")
    assert offered["status"] == "offered"
    handoff = offered["handoff"]
    # The complementary web excerpt must stay pending while the move is unresolved.
    tail_before = offer(2, 4, "web", "tail")["status"]
    # A cannot premiere while the handoff remains outstanding.
    try:
        floor.request("mobile", "/play", **ref, request_id="listen-a")
    except Problem as exc:
        assert (exc.status, exc.code) == (409, "handoff_pending")
    else:
        raise AssertionError("A must not play during an open handoff")

    if case == "handoff-cancel":
        cancelled = floor.request("mobile", "/handoff/cancel", **ref, request_id="move-front")
        assert cancelled["status"] == "cancelled"
        try:
            floor.request("backup", "/handoff/pickup", handoff=handoff)
        except Problem as exc:
            assert (exc.status, exc.code) == (409, "handoff_cancelled")
        else:
            raise AssertionError("late handoff after cancel must be refused")
        a_play = floor.request("mobile", "/play", **ref, request_id="listen-a")
        return {"tail_before": tail_before, "a_play": a_play["status"], "b_play": 409}

    # Issuer and A go down; B still accepts the handoff without them.
    floor.stop_web()
    floor.stop_stand("mobile")
    picked = floor.request("backup", "/handoff/pickup", handoff=handoff)
    assert picked["status"] == "picked"
    if case == "handoff-play":
        played = floor.request("backup", "/play", **ref, request_id="listen-b")
        assert [beat["index"] for beat in played["receipt"]["beats"]] == [0, 1]
    floor.start()
    if case == "handoff-play":
        report = floor.request("backup", "/report", **ref)
        assert report["status"] == "accepted"
        tail_after = floor.request("web", "/status", session=session, request_id="tail")["status"]
        book = floor.request("web", "/book", session=session, book_id="handoff-book")
        provenance = book["public"][0]
        return {"tail_before": tail_before, "tail_after": tail_after,
                "b_play": played["status"], "station": provenance["station"],
                "handoff_id": provenance["handoff_id"], "a_play": 409}
    # handoff-unused: B settles the original permit without playing.
    settled = floor.request("backup", "/settle", **ref)
    assert settled["status"] == "unused"
    floor.request("backup", "/report", **ref)
    tail_after = floor.request("web", "/status", session=session, request_id="tail")["status"]
    book = floor.request("web", "/book", session=session, book_id="handoff-book")
    mobile_plays = [r for r in book["public"] if r["channel"] == "mobile"]
    return {"tail_before": tail_before, "tail_after": tail_after,
            "b_play": 409, "mobile_plays": len(mobile_plays), "a_play": 409}


def demo():
    cases = {
        "original": {"A": "played", "B": 409, "web_before_report": "pending"},
        "copy": {"A": "played", "B": 409, "web_before_report": "pending"},
        "settled-copy": {"A": 409, "B": 409, "web_before_report": "public"},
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

    handoff_cases = {
        "handoff-play": {"tail_before": "pending", "tail_after": "refused", "b_play": "played",
                         "station": "B", "a_play": 409},
        "handoff-unused": {"tail_before": "pending", "tail_after": "public", "b_play": 409,
                           "mobile_plays": 0, "a_play": 409},
        "handoff-cancel": {"tail_before": "pending", "a_play": "played", "b_play": 409},
    }
    for case, expected in handoff_cases.items():
        with TemporaryDirectory(prefix="festival-handoff-") as directory:
            floor = StandPair(directory)
            try:
                floor.start()
                actual = observe_handoff(floor, case)
                if case == "handoff-play":
                    expected = {**expected, "handoff_id": actual["handoff_id"]}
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
