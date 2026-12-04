import json

from extract.proofs import build_proof, decode_stored_proof, encode_proof
from recording.revisions import RevisionStore
from service_support import Problem, canonical


class ExcerptCatalog:
    def __init__(self, db):
        self.db = db
        self.revisions = RevisionStore(db)

    @staticmethod
    def install(db):
        db.execute('''CREATE TABLE IF NOT EXISTS excerpts (
            session TEXT NOT NULL, excerpt_id TEXT NOT NULL, proof TEXT NOT NULL,
            PRIMARY KEY (session, excerpt_id)
        )''')

    def preview(self, session, revision, start, end):
        recording = self.revisions.read_revision(session, revision)
        proof = build_proof(recording, start, end)
        self.db.execute('''INSERT INTO excerpts VALUES (?, ?, ?)
            ON CONFLICT (session, excerpt_id) DO NOTHING''', (session, proof.excerpt_id, canonical(encode_proof(proof))))
        return proof

    def read_excerpt(self, session, excerpt_id):
        row = self.db.execute('SELECT proof FROM excerpts WHERE session = ? AND excerpt_id = ?', (session, excerpt_id)).fetchone()
        if row is None:
            raise Problem(404, 'excerpt_not_found')
        return decode_stored_proof(json.loads(row['proof']))

    def list_excerpts(self, session):
        rows = self.db.execute('SELECT proof FROM excerpts WHERE session = ? ORDER BY excerpt_id', (session,))
        return [json.loads(row['proof']) for row in rows]
