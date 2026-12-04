from extract.catalog import ExcerptCatalog
from publish.issue_store import IssueStore
from reconcile.book_store import BookStore
from reconcile.provenance import verify_outcome_binding, verify_receipt_origin
from recording.revisions import RevisionStore
from service_support import Problem, canonical


class ReceiptAcceptor:
    def __init__(self, db):
        self.issues = IssueStore(db)
        self.catalog = ExcerptCatalog(db)
        self.revisions = RevisionStore(db)
        self.books = BookStore(db)

    def accept_receipt(self, session, receipt):
        verified = verify_receipt_origin(session, receipt, self.issues, self.catalog, self.revisions)
        offer = verified.offer
        if offer.channel == 'mobile':
            current = (offer.outcome or {}).get('receipt')
            if canonical(current) != canonical(receipt):
                raise Problem(409, 'unverified_receipt')
        return self.books.record_receipt(verified.origin.session, receipt)

    def verify_mobile_outcome(self, session, outcome):
        return verify_outcome_binding(session, outcome, self.issues, self.catalog, self.revisions)
