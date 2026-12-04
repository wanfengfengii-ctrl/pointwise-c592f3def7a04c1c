from extract.catalog import ExcerptCatalog
from extract.proofs import encode_proof
from publish.approval import CoverageDecision, decide_offer
from publish.issue_store import IssueStore, OfferRecord
from reconcile.accept import ReceiptAcceptor
from recording.premiere_copy import SessionStore
from recording.revisions import RevisionStore
from service_support import Problem, stable_id, write_transaction


class OfferService:
    def __init__(self, db):
        self.db = db
        self.sessions = SessionStore(db)
        self.revisions = RevisionStore(db)
        self.catalog = ExcerptCatalog(db)
        self.issues = IssueStore(db)
        self.receipts = ReceiptAcceptor(db)

    def offer(self, session, excerpt_id, channel, request_id):
        if channel not in ('web', 'mobile'):
            raise Problem(400, 'invalid_channel')
        with write_transaction(self.db):
            self.sessions.read_session(session)
            previous = self.issues.read_offer(session, request_id)
            if previous is not None:
                if (previous.excerpt_id, previous.channel) != (excerpt_id, channel):
                    raise Problem(409, 'offer_request_conflict')
                return self._resume(previous)
            return self._decide(self.catalog.read_excerpt(session, excerpt_id), channel, request_id)

    def status(self, session, request_id):
        with write_transaction(self.db):
            self.sessions.read_session(session)
            record = self.issues.read_offer(session, request_id)
            if record is None:
                raise Problem(404, 'offer_not_found')
            return self._resume(record)

    def _resume(self, record):
        if record.state != 'pending':
            return record.response()
        proof = self.catalog.read_excerpt(record.session, record.excerpt_id)
        return self._decide(proof, record.channel, record.request_id)

    def _decide(self, proof, channel, request_id):
        origin = proof.origin
        session = origin.session
        recording = self.sessions.require_premiere_copy(self.revisions, session, origin.frozen_id)
        confirmed, outstanding = self.issues.read_coverage_inputs(session, recording.frozen_id)
        decision = decide_offer(len(recording.beats), origin.span, confirmed, outstanding,
                                self.issues.read_premiere(session) == recording.frozen_id)
        result = {'session': session, 'request_id': request_id, 'excerpt_id': proof.excerpt_id, 'channel': channel}
        permit_id = None
        if decision != CoverageDecision.ALLOW:
            state = decision.value
            result['reason'] = 'awaiting_mobile_outcome' if decision == CoverageDecision.PENDING else 'full_coverage'
        elif channel == 'web':
            state = 'public'
            result['receipt'] = {
                **encode_proof(proof), 'channel': 'web', 'offer_request': request_id,
                'receipt_id': stable_id('w', session, request_id),
            }
        else:
            state = 'issued'
            permit_id = stable_id('m', session, request_id)
            result['permit'] = {
                'session': session, 'revision': origin.revision, 'frozen_id': origin.frozen_id,
                'start': origin.span.start, 'end': origin.span.end, 'excerpt_id': proof.excerpt_id,
                'permit_id': permit_id, 'offer_request': request_id,
            }
            result['proof'] = encode_proof(proof)
        result['status'] = state
        record = OfferRecord(session, request_id, proof.excerpt_id, origin.frozen_id, origin.span,
                             channel, state, result, permit_id)
        self.issues.write_offer(record)
        if state == 'public':
            self.receipts.accept_receipt(session, result['receipt'])
        return record.response()

    def accept_mobile_outcome(self, session, outcome):
        with write_transaction(self.db):
            offer = self.receipts.verify_mobile_outcome(session, outcome)
            self.issues.record_mobile_outcome(offer, outcome)
            if outcome['status'] == 'played':
                self.receipts.accept_receipt(session, outcome['receipt'])
            return {'status': 'accepted', 'outcome': outcome}
