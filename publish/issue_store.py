import json
from dataclasses import dataclass

from extract.ranges import BeatRange
from service_support import Problem, canonical


@dataclass(frozen=True)
class OfferRecord:
    session: str
    request_id: str
    excerpt_id: str
    frozen_id: str
    span: BeatRange
    channel: str
    state: str
    result: dict
    permit_id: str | None = None
    outcome: dict | None = None

    def response(self):
        if self.state != 'issued':
            return self.result
        if self.outcome is None:
            return {**self.result, 'mobile_status': 'pending'}
        return {**self.result, 'mobile_status': self.outcome['status'], 'outcome': self.outcome}


class IssueStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.executescript('''
            CREATE TABLE IF NOT EXISTS offers (
                session TEXT NOT NULL, request_id TEXT NOT NULL, excerpt_id TEXT NOT NULL,
                frozen_id TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL,
                channel TEXT NOT NULL CHECK (channel IN ('web', 'mobile')),
                state TEXT NOT NULL CHECK (state IN ('pending', 'refused', 'public', 'issued')),
                result TEXT NOT NULL, permit_id TEXT, outcome TEXT,
                PRIMARY KEY (session, request_id), UNIQUE (session, permit_id)
            );
            CREATE INDEX IF NOT EXISTS offers_by_recording ON offers (session, frozen_id);
            CREATE TABLE IF NOT EXISTS premieres (
                session TEXT PRIMARY KEY NOT NULL, frozen_id TEXT NOT NULL
            );
        ''')

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        return OfferRecord(
            row['session'], row['request_id'], row['excerpt_id'], row['frozen_id'],
            BeatRange(row['start'], row['end']), row['channel'], row['state'],
            json.loads(row['result']), row['permit_id'], json.loads(row['outcome']) if row['outcome'] else None,
        )

    def read_offer(self, session, request_id):
        row = self.db.execute('SELECT * FROM offers WHERE session = ? AND request_id = ?', (session, request_id)).fetchone()
        return self._decode(row)

    def read_permit(self, session, permit_id):
        row = self.db.execute('SELECT * FROM offers WHERE session = ? AND permit_id = ?', (session, permit_id)).fetchone()
        return self._decode(row)

    def write_offer(self, offer):
        cursor = self.db.execute('''INSERT INTO offers
            (session, request_id, excerpt_id, frozen_id, start, end, channel, state, result, permit_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session, request_id) DO UPDATE SET
                state = excluded.state, result = excluded.result, permit_id = excluded.permit_id
            WHERE offers.state = 'pending' AND offers.excerpt_id = excluded.excerpt_id
                AND offers.channel = excluded.channel AND offers.frozen_id = excluded.frozen_id''',
            (offer.session, offer.request_id, offer.excerpt_id, offer.frozen_id, offer.span.start,
             offer.span.end, offer.channel, offer.state, canonical(offer.result), offer.permit_id))
        if cursor.rowcount != 1:
            raise Problem(409, 'offer_conflict')

    def read_coverage_inputs(self, session, frozen_id):
        rows = self.db.execute('''SELECT start, end, state, outcome FROM offers
            WHERE session = ? AND frozen_id = ? AND state IN ('issued', 'public')''', (session, frozen_id))
        confirmed, outstanding = [], []
        for row in rows:
            if row['state'] == 'public':
                confirmed.append(BeatRange(row['start'], row['end']))
            elif row['outcome'] is None:
                outstanding.append(BeatRange(row['start'], row['end']))
            else:
                outcome = json.loads(row['outcome'])
                if outcome['status'] == 'played':
                    receipt = outcome['receipt']
                    confirmed.append(BeatRange(receipt['start'], receipt['end']))
        return confirmed, outstanding

    def read_session_offers(self, session):
        rows = self.db.execute('SELECT * FROM offers WHERE session = ? ORDER BY request_id', (session,))
        return [self._decode(row) for row in rows]

    def record_mobile_outcome(self, offer, outcome):
        if offer.outcome is not None:
            if canonical(offer.outcome) != canonical(outcome):
                raise Problem(409, 'outcome_conflict')
            return
        self.db.execute('UPDATE offers SET outcome = ? WHERE session = ? AND request_id = ?',
                        (canonical(outcome), offer.session, offer.request_id))

    def read_premiere(self, session):
        row = self.db.execute('SELECT frozen_id FROM premieres WHERE session = ?', (session,)).fetchone()
        return row['frozen_id'] if row else None

    def record_premiere(self, session, frozen_id):
        self.db.execute('INSERT INTO premieres VALUES (?, ?) ON CONFLICT (session) DO NOTHING', (session, frozen_id))
        if self.read_premiere(session) != frozen_id:
            raise Problem(409, 'premiere_conflict')
