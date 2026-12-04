import argparse
from contextlib import closing
from dataclasses import asdict

from extract.catalog import ExcerptCatalog
from extract.proofs import encode_proof
from publish.issue_store import IssueStore
from publish.offers import OfferService
from publish.premiere import premiere
from reconcile.accept import ReceiptAcceptor
from reconcile.book_store import BookStore
from reconcile.session_book import SessionBookService
from recording.bootstrap import DEFAULT_SAMPLE, initialize_sessions
from recording.intake import freeze
from recording.premiere_copy import SessionStore
from recording.revisions import RevisionStore
from service_support import (JsonHandler, LocalServer, Problem, canonical, identifier, object_value,
                             open_database, post_json, write_transaction)


class WebRequestHandler(JsonHandler):
    def dispatch(self, path, data):
        if path == '/mobile-outcome':
            return self._mobile_outcome(data)
        with closing(open_database(self.server.database)) as db:
            if path == '/freeze':
                return freeze(db, data)
            return self._session_request(db, path, data)

    def _mobile_outcome(self, data):
        session = identifier(data.get('session'), 'session')
        outcome = object_value(data.get('outcome'), 'outcome')
        permit = object_value(outcome.get('permit'), 'permit')
        if permit.get('session') != session:
            raise Problem(409, 'receipt_session_conflict')
        permit_id = identifier(permit.get('permit_id'), 'permit_id')
        # Resolve the remote fact before taking a local write lock.
        authoritative = post_json(self.server.peer, '/outcome', {'session': session, 'permit_id': permit_id})
        if authoritative.get('status') not in ('played', 'unused') or canonical(outcome) != canonical(authoritative):
            raise Problem(409, 'unverified_outcome')
        with closing(open_database(self.server.database)) as db:
            return OfferService(db).accept_mobile_outcome(session, authoritative)

    def _session_request(self, db, path, data):
        session = identifier(data.get('session'), 'session')
        spec = SessionStore(db).read_session(session)
        issues = IssueStore(db)
        catalog = ExcerptCatalog(db)
        match path:
            case '/session':
                return {**asdict(spec), 'premiere_frozen_id': issues.read_premiere(session)}
            case '/preview':
                revision = identifier(data.get('revision'), 'revision')
                with write_transaction(db):
                    return encode_proof(catalog.preview(session, revision, data.get('start'), data.get('end')))
            case '/excerpt':
                excerpt_id = identifier(data.get('excerpt_id'), 'excerpt_id')
                return encode_proof(catalog.read_excerpt(session, excerpt_id))
            case '/catalog':
                return {'excerpts': catalog.list_excerpts(session)}
            case '/offer':
                return OfferService(db).offer(session, identifier(data.get('excerpt_id'), 'excerpt_id'),
                                              data.get('channel'), identifier(data.get('request_id'), 'request_id'))
            case '/status':
                return OfferService(db).status(session, identifier(data.get('request_id'), 'request_id'))
            case '/public':
                record = issues.read_offer(session, identifier(data.get('request_id'), 'request_id'))
                if record is None or record.state != 'public':
                    raise Problem(404, 'public_excerpt_not_found')
                return record.response()
            case '/permit':
                record = issues.read_permit(session, identifier(data.get('permit_id'), 'permit_id'))
                if record is None:
                    raise Problem(404, 'permit_not_found')
                return {'permit': record.result['permit'], 'proof': record.result['proof']}
            case '/receipt':
                with write_transaction(db):
                    receipt = ReceiptAcceptor(db).accept_receipt(session, object_value(data.get('receipt'), 'receipt'))
                return {'status': 'accepted', 'receipt': receipt}
            case '/premiere':
                return premiere(db, session, identifier(data.get('frozen_id'), 'frozen_id'))
            case '/book':
                return SessionBookService(db).book(session, identifier(data.get('book_id'), 'book_id'))
            case _:
                raise Problem(404, 'route_not_found')


def serve_web(database, port=0, mobile_url=None, defaults=DEFAULT_SAMPLE):
    with closing(open_database(database)) as db:
        for store in (SessionStore, RevisionStore, ExcerptCatalog, IssueStore, BookStore):
            store.install(db)
        initialize_sessions(db, defaults)
    return LocalServer(port, WebRequestHandler, database, mobile_url)


def main():
    parser = argparse.ArgumentParser(description='Run the festival web issuer on loopback')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8401)
    parser.add_argument('--mobile-url', default='http://127.0.0.1:8402')
    parser.add_argument('--defaults', default=DEFAULT_SAMPLE)
    args = parser.parse_args()
    with serve_web(args.db, args.port, args.mobile_url, args.defaults) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
