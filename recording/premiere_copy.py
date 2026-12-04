from dataclasses import dataclass

from service_support import Problem


@dataclass(frozen=True)
class SessionSpec:
    session: str
    premiere_revision: str


class SessionStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.execute('''CREATE TABLE IF NOT EXISTS sessions (
            session TEXT PRIMARY KEY NOT NULL, premiere_revision TEXT NOT NULL
        )''')

    def insert_missing(self, spec):
        self.db.execute('''INSERT INTO sessions VALUES (?, ?)
            ON CONFLICT (session) DO NOTHING''', (spec.session, spec.premiere_revision))

    def read_session(self, session):
        row = self.db.execute('SELECT * FROM sessions WHERE session = ?', (session,)).fetchone()
        if row is None:
            raise Problem(404, 'session_not_found')
        return SessionSpec(row['session'], row['premiere_revision'])

    def require_premiere_copy(self, revisions, session, frozen_id):
        spec = self.read_session(session)
        designated = revisions.read_revision(session, spec.premiere_revision)
        if designated.frozen_id != frozen_id:
            raise Problem(409, 'wrong_premiere_copy')
        return designated
