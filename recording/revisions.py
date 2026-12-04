import json
from dataclasses import asdict, dataclass

from recording.beats import Beat
from service_support import Problem, canonical, stable_id


@dataclass(frozen=True)
class FrozenRecording:
    session: str
    revision: str
    frozen_id: str
    beats: tuple[Beat, ...]

    def summary(self):
        return {'session': self.session, 'revision': self.revision, 'frozen_id': self.frozen_id, 'length': len(self.beats)}


class RevisionStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.execute('''CREATE TABLE IF NOT EXISTS recordings (
            session TEXT NOT NULL, revision TEXT NOT NULL, frozen_id TEXT NOT NULL UNIQUE,
            beats TEXT NOT NULL, PRIMARY KEY (session, revision)
        )''')

    def freeze_revision(self, session, revision, beats):
        data = [asdict(beat) for beat in beats]
        frozen_id = stable_id('f', session, revision, data)
        self.db.execute('''INSERT INTO recordings VALUES (?, ?, ?, ?)
            ON CONFLICT (session, revision) DO NOTHING''', (session, revision, frozen_id, canonical(data)))
        current = self.read_revision(session, revision)
        if current.beats != beats:
            raise Problem(409, 'frozen_revision_conflict')
        return current

    @staticmethod
    def _recording(row):
        if row is None:
            raise Problem(404, 'recording_not_found')
        beats = tuple(Beat(**item) for item in json.loads(row['beats']))
        return FrozenRecording(row['session'], row['revision'], row['frozen_id'], beats)

    def read_revision(self, session, revision):
        row = self.db.execute('SELECT * FROM recordings WHERE session = ? AND revision = ?', (session, revision)).fetchone()
        return self._recording(row)

    def read_frozen(self, session, frozen_id):
        row = self.db.execute('SELECT * FROM recordings WHERE session = ? AND frozen_id = ?', (session, frozen_id)).fetchone()
        return self._recording(row)
