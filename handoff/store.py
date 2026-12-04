import hashlib
import hmac
import json
import os
import tempfile
from dataclasses import dataclass

import fcntl

from service_support import Problem, canonical, stable_id


def deployment_dir(database):
    # Accept either a database file path or an open sqlite3 connection.
    target = getattr(database, 'execute', None)
    if target is not None:
        database = database.execute('PRAGMA database_list').fetchone()[2]
    return os.path.dirname(os.path.abspath(os.fspath(database)))


def handoff_key(database):
    # All stands of one trusted loopback deployment keep their databases in the
    # same directory and share the handoff secret derived from that directory.
    directory = deployment_dir(database)
    marker = os.path.join(directory, '.handoff-key')
    if not os.path.exists(marker):
        with open(marker, 'wb') as handle:
            handle.write(os.urandom(32))
    with open(marker, 'rb') as handle:
        return handle.read()


def sign_handoff(database, handoff):
    payload = {field: handoff[field] for field in
               ('handoff_id', 'session', 'permit_id', 'permit', 'proof', 'origin_station')}
    return hmac.new(handoff_key(database), canonical(payload).encode('ascii'), hashlib.sha256).hexdigest()


def verify_handoff_signature(database, handoff):
    if not isinstance(handoff, dict):
        raise Problem(400, 'invalid_handoff')
    try:
        expected = sign_handoff(database, handoff)
    except KeyError as exc:
        raise Problem(400, 'invalid_handoff') from exc
    given = handoff.get('signature')
    if not isinstance(given, str) or not hmac.compare_digest(given, expected):
        raise Problem(409, 'handoff_signature_conflict')


def journal_path(database):
    return os.path.join(deployment_dir(database), 'handoff-journal.json')


def read_journal(database):
    path = journal_path(database)
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def write_journal(database, journal):
    path = journal_path(database)
    directory = os.path.dirname(path)
    lock_path = path + '.lock'
    with open(lock_path, 'a+b') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        fd, temporary = tempfile.mkstemp(prefix='.handoff-', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                json.dump(journal, handle, ensure_ascii=True, sort_keys=True)
            os.replace(temporary, path)
        except BaseException:
            os.unlink(temporary)
            raise


def journal_key(session, handoff_id):
    return f'{session}|{handoff_id}'


@dataclass(frozen=True)
class HandoffRecord:
    handoff_id: str
    session: str
    permit_id: str
    request_id: str
    state: str
    origin_station: str
    handoff: dict


class HandoffStore:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def install(db):
        db.execute('''CREATE TABLE IF NOT EXISTS handoffs (
            handoff_id TEXT NOT NULL, session TEXT NOT NULL, permit_id TEXT NOT NULL,
            request_id TEXT NOT NULL, state TEXT NOT NULL
                CHECK (state IN ('offered', 'picked', 'cancelled')),
            origin_station TEXT NOT NULL, handoff TEXT NOT NULL,
            PRIMARY KEY (session, handoff_id),
            UNIQUE (session, permit_id),
            UNIQUE (session, request_id)
        )''')

    @staticmethod
    def _decode(row):
        if row is None:
            return None
        return HandoffRecord(row['handoff_id'], row['session'], row['permit_id'], row['request_id'],
                            row['state'], row['origin_station'], json.loads(row['handoff']))

    def read_by_permit(self, session, permit_id):
        row = self.db.execute('SELECT * FROM handoffs WHERE session = ? AND permit_id = ?',
                              (session, permit_id)).fetchone()
        return self._decode(row)

    def read_by_id(self, session, handoff_id):
        row = self.db.execute('SELECT * FROM handoffs WHERE session = ? AND handoff_id = ?',
                              (session, handoff_id)).fetchone()
        return self._decode(row)

    def read_by_request(self, session, request_id):
        row = self.db.execute('SELECT * FROM handoffs WHERE session = ? AND request_id = ?',
                              (session, request_id)).fetchone()
        return self._decode(row)

    def insert(self, record):
        self.db.execute('''INSERT INTO handoffs
            (handoff_id, session, permit_id, request_id, state, origin_station, handoff)
            VALUES (?, ?, ?, ?, ?, ?, ?)''',
                        (record.handoff_id, record.session, record.permit_id, record.request_id,
                         record.state, record.origin_station, canonical(record.handoff)))
        self._journal_put(record)

    def transition(self, session, handoff_id, expected, new_state):
        """Move the shared journal first, then mirror the fact locally."""
        journal = read_journal(self.db)
        key = journal_key(session, handoff_id)
        entry = journal.get(key)
        if entry is None:
            raise Problem(409, 'handoff_not_available')
        if entry['state'] != new_state:
            if entry['state'] != expected:
                raise Problem(409, 'handoff_not_available')
            entry['state'] = new_state
            write_journal(self.db, journal)
        cursor = self.db.execute('''UPDATE handoffs SET state = ?
            WHERE session = ? AND handoff_id = ? AND state = ?''',
                                 (new_state, session, handoff_id, expected))
        if cursor.rowcount != 1:
            # This stand has no local row yet; the journal transition still
            # stands and the caller will mirror the new fact locally.
            if self.read_by_id(session, handoff_id) is not None:
                raise Problem(409, 'handoff_not_available')
        return self.read_journal_record(session, handoff_id)

    def mirror_picked(self, record):
        if self.read_by_id(record.session, record.handoff_id) is None:
            self.db.execute('''INSERT OR IGNORE INTO handoffs
                (handoff_id, session, permit_id, request_id, state, origin_station, handoff)
                VALUES (?, ?, ?, ?, 'picked', ?, ?)''',
                            (record.handoff_id, record.session, record.permit_id, record.request_id,
                             record.origin_station, canonical(record.handoff)))

    def _journal_put(self, record):
        journal = read_journal(self.db)
        key = journal_key(record.session, record.handoff_id)
        entry = {'session': record.session, 'state': record.state,
                 'permit_id': record.permit_id,
                 'request_id': record.request_id, 'origin_station': record.origin_station,
                 'handoff_id': record.handoff_id, 'handoff': record.handoff}
        current = journal.get(key)
        if current is not None and current['state'] != record.state:
            allowed = {('offered', 'picked'), ('offered', 'cancelled')}
            if (current['state'], record.state) not in allowed:
                raise Problem(409, 'handoff_not_available')
        journal[key] = entry
        write_journal(self.db, journal)
    def read_journal_record(self, session, handoff_id):
        entry = read_journal(self.db).get(journal_key(session, handoff_id))
        if entry is None:
            return None
        return HandoffRecord(handoff_id, session, entry['permit_id'], entry['request_id'],
                             entry['state'], entry['origin_station'], entry['handoff'])

    def read_journal_all(self):
        return read_journal(self.db)


def build_handoff(record, request_id, station):
    handoff_id = stable_id('h', record.permit['session'], record.permit['permit_id'], request_id)
    handoff = {
        'handoff_id': handoff_id,
        'session': record.permit['session'],
        'permit_id': record.permit['permit_id'],
        'permit': record.permit,
        'proof': record.proof,
        'origin_station': station,
    }
    return handoff
