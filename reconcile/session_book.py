from publish.issue_store import IssueStore
from reconcile.book_store import BookStore
from reconcile.results import read_book_result
from recording.premiere_copy import SessionStore
from service_support import write_transaction


def build_session_book(session, book_id, offers, receipts):
    pending = []
    for offer in offers:
        item = {'request_id': offer.request_id, 'excerpt_id': offer.excerpt_id, 'channel': offer.channel}
        if offer.state == 'pending':
            pending.append({**item, 'kind': 'offer'})
        elif offer.state == 'issued' and offer.outcome is None:
            pending.append({**item, 'kind': 'mobile', 'permit_id': offer.permit_id})
    return {'session': session, 'book_id': book_id, 'public': receipts, 'pending': pending}


class SessionBookService:
    def __init__(self, db):
        self.db = db
        self.books = BookStore(db)
        self.issues = IssueStore(db)
        self.sessions = SessionStore(db)

    def book(self, session, book_id):
        with write_transaction(self.db):
            self.sessions.read_session(session)
            previous = read_book_result(self.books, session, book_id)
            if previous is not None:
                return previous
            offers = self.issues.read_session_offers(session)
            receipts = self.books.read_session_receipts(session)
            snapshot = build_session_book(session, book_id, offers, receipts)
            self.books.save_snapshot(session, book_id, snapshot)
            return snapshot
