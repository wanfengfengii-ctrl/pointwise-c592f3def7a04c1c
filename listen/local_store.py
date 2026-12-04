import json
from dataclasses import dataclass

from listen.receipts import decode_playback_receipt, played_outcome, unused_outcome
from service_support import Problem, canonical


@dataclass(frozen=True)
class MobileRecord:
    permit: dict
    proof: dict | None
    phase: str
    terminal: dict | None


class MobileStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.execute('''CREATE TABLE IF NOT EXISTS mobile_records (
            session TEXT NOT NULL, permit_id TEXT NOT NULL, permit TEXT NOT NULL,
            proof TEXT, phase TEXT NOT NULL, play_request TEXT, terminal TEXT,
            PRIMARY KEY (session, permit_id), UNIQUE (session, play_request),
            CHECK (
                (phase = 'picked' AND proof IS NOT NULL AND play_request IS NULL AND terminal IS NULL) OR
                (phase = 'played' AND proof IS NOT NULL AND play_request IS NOT NULL AND terminal IS NOT NULL) OR
                (phase = 'unused' AND play_request IS NULL AND terminal IS NOT NULL)
            )
        )''')

    def read_record(self, session, permit_id):
        row = self.db.execute('SELECT * FROM mobile_records WHERE session = ? AND permit_id = ?', (session, permit_id)).fetchone()
        if row is None:
            return None
        return MobileRecord(json.loads(row['permit']), json.loads(row['proof']) if row['proof'] else None,
                            row['phase'], json.loads(row['terminal']) if row['terminal'] else None)

    def store_pickup(self, permit, proof):
        self.db.execute('''INSERT INTO mobile_records (session, permit_id, permit, proof, phase)
            VALUES (?, ?, ?, ?, 'picked')''',
            (permit['session'], permit['permit_id'], canonical(permit), canonical(proof)))

    def commit_play(self, record, receipt):
        terminal = played_outcome(record.permit, receipt)
        cursor = self.db.execute('''UPDATE mobile_records SET phase = 'played', play_request = ?, terminal = ?
            WHERE session = ? AND permit_id = ? AND phase = 'picked' ''',
            (receipt.play_request, canonical(terminal), receipt.session, receipt.permit_id))
        if cursor.rowcount != 1:
            raise Problem(409, 'permit_not_playable')
        return terminal

    def commit_unused(self, permit, station=None, handoff_id=None):
        terminal = unused_outcome(permit, station, handoff_id)
        cursor = self.db.execute('''INSERT INTO mobile_records (session, permit_id, permit, phase, terminal)
            VALUES (?, ?, ?, 'unused', ?)
            ON CONFLICT (session, permit_id) DO UPDATE SET phase = 'unused', terminal = excluded.terminal
            WHERE mobile_records.phase = 'picked' ''',
            (permit['session'], permit['permit_id'], canonical(permit), canonical(terminal)))
        if cursor.rowcount != 1:
            raise Problem(409, 'permit_already_final')
        return terminal

    def read_play_receipt(self, session, request_id):
        row = self.db.execute('SELECT terminal FROM mobile_records WHERE session = ? AND play_request = ?', (session, request_id)).fetchone()
        if row is None:
            return None
        return decode_playback_receipt(json.loads(row['terminal'])['receipt'])

    def list_playbacks(self, session):
        rows = self.db.execute('''SELECT terminal FROM mobile_records
            WHERE session = ? AND phase = 'played' ORDER BY permit_id''', (session,))
        return [json.loads(row['terminal'])['receipt'] for row in rows]
