import argparse
import sqlite3
from contextlib import closing

from listen.admission import pickup
from listen.local_store import MobileStore
from listen.playback import play
from listen.settlement import SettlementResult, read_outcome, settle
from service_support import JsonHandler, LocalServer, Problem, identifier, object_value, open_database, post_json


class MobileRequestHandler(JsonHandler):
    def _lookup(self, session, permit_id):
        try:
            return post_json(self.server.peer, '/permit', {'session': session, 'permit_id': permit_id})
        except Problem as exc:
            if exc.status == 404:
                return None
            raise

    def dispatch(self, path, data):
        if path == '/pickup':
            permit = object_value(data.get('permit'), 'permit')
            proof = object_value(data.get('proof'), 'proof')
            with closing(open_database(self.server.database)) as db:
                return pickup(MobileStore(db), permit, proof, self._lookup)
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
            return post_json(self.server.peer, '/mobile-outcome', {'session': session, 'outcome': outcome})
        try:
            with closing(open_database(self.server.database)) as db:
                store = MobileStore(db)
                if path == '/play':
                    return play(store, session, permit_id, identifier(data.get('request_id'), 'request_id'))
                if path == '/settle':
                    return settle(store, session, permit_id, self._lookup).response()
                if path == '/outcome':
                    return read_outcome(store, session, permit_id).response()
        except sqlite3.OperationalError:
            if path == '/settle':
                return SettlementResult(session, permit_id).response()
            raise
        raise Problem(404, 'route_not_found')


def serve_mobile(database, port=0, web_url=None):
    with closing(open_database(database)) as db:
        MobileStore.install(db)
    return LocalServer(port, MobileRequestHandler, database, web_url)


def main():
    parser = argparse.ArgumentParser(description='Run the festival mobile stand on loopback')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8402)
    parser.add_argument('--web-url', default='http://127.0.0.1:8401')
    args = parser.parse_args()
    with serve_mobile(args.db, args.port, args.web_url) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
