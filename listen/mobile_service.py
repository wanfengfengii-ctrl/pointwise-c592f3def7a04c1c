import argparse
import sqlite3
from contextlib import closing

from handoff import current_cutoff
from handoff.service import cancel_handoff, handoff_status, pickup_handoff, start_handoff
from handoff.store import HandoffStore
from listen.admission import pickup
from listen.local_store import MobileStore
from listen.playback import play
from listen.settlement import SettlementResult, read_outcome, settle
from service_support import JsonHandler, LocalServer, Problem, canonical, identifier, object_value, open_database, post_json


class MobileRequestHandler(JsonHandler):
    def do_GET(self):
        if self.path != '/config':
            self.send_error(404)
            return
        body = canonical({'cancel_cutoff': current_cutoff(),
                          'station': self.server.station_id}).encode('ascii')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _lookup(self, session, permit_id):
        try:
            return post_json(self.server.peer, '/permit', {'session': session, 'permit_id': permit_id})
        except Problem as exc:
            if exc.status == 404:
                return None
            raise

    def _handoff(self, db, path, data):
        mobile = MobileStore(db)
        handoffs = HandoffStore(db)
        station = self.server.station_id
        cutoff = current_cutoff()
        if path == '/handoff/start':
            if station != 'A':
                raise Problem(409, 'handoff_station_conflict')
            return start_handoff(mobile, handoffs, station,
                                 identifier(data.get('session'), 'session'),
                                 identifier(data.get('permit_id'), 'permit_id'),
                                 identifier(data.get('request_id'), 'request_id'), cutoff)
        if path == '/handoff/pickup':
            if station == 'A':
                raise Problem(409, 'handoff_station_conflict')
            return pickup_handoff(mobile, handoffs, station, object_value(data.get('handoff'), 'handoff'))
        if path == '/handoff/cancel':
            if station != 'A':
                raise Problem(409, 'handoff_station_conflict')
            return cancel_handoff(mobile, handoffs,
                                  identifier(data.get('session'), 'session'),
                                  identifier(data.get('permit_id'), 'permit_id'),
                                  identifier(data.get('request_id'), 'request_id'), cutoff)
        if path == '/handoff/status':
            return handoff_status(mobile, handoffs, station,
                                  identifier(data.get('session'), 'session'),
                                  identifier(data.get('permit_id'), 'permit_id'))
        raise Problem(404, 'route_not_found')

    def dispatch(self, path, data):
        if path.startswith('/handoff/'):
            with closing(open_database(self.server.database)) as db:
                return self._handoff(db, path, data)
        if path == '/pickup':
            permit = object_value(data.get('permit'), 'permit')
            proof = object_value(data.get('proof'), 'proof')
            with closing(open_database(self.server.database)) as db:
                return pickup(MobileStore(db), permit, proof, self._lookup, self.server.station_id)
        session = identifier(data.get('session'), 'session')
        if path == '/playbacks':
            with closing(open_database(self.server.database)) as db:
                return {'receipts': MobileStore(db).list_playbacks(session)}
        permit_id = identifier(data.get('permit_id'), 'permit_id')
        if path == '/report':
            with closing(open_database(self.server.database)) as db:
                outcome = read_outcome(MobileStore(db), session, permit_id).response()
            if outcome['status'] == 'pending':
                return outcome
            payload = {'session': session, 'outcome': outcome}
            if self.server.station_id != 'A':
                payload['station'] = self.server.station_id
            return post_json(self.server.peer, '/mobile-outcome', payload)
        try:
            with closing(open_database(self.server.database)) as db:
                store = MobileStore(db)
                if path == '/play':
                    return play(store, session, permit_id,
                                identifier(data.get('request_id'), 'request_id'),
                                self.server.station_id)
                if path == '/settle':
                    return settle(store, session, permit_id, self._lookup,
                                  self.server.station_id).response()
                if path == '/outcome':
                    return read_outcome(store, session, permit_id).response()
        except sqlite3.OperationalError:
            if path == '/settle':
                return SettlementResult(session, permit_id).response()
            raise
        raise Problem(404, 'route_not_found')


def serve_mobile(database, port=0, web_url=None, station_id='A'):
    with closing(open_database(database)) as db:
        MobileStore.install(db)
        HandoffStore.install(db)
    return LocalServer(port, MobileRequestHandler, database, web_url, station_id=station_id)


def main():
    parser = argparse.ArgumentParser(description='Run the festival mobile stand on loopback')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8402)
    parser.add_argument('--web-url', default='http://127.0.0.1:8401')
    parser.add_argument('--station-id', default='A', choices=('A', 'B'))
    args = parser.parse_args()
    with serve_mobile(args.db, args.port, args.web_url, args.station_id) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
