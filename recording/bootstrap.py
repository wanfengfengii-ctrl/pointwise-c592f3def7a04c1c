import json
from pathlib import Path

from recording.premiere_copy import SessionSpec, SessionStore
from service_support import Problem, identifier, object_value, write_transaction

DEFAULT_SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'festival.json'


def load_default_sessions(path=DEFAULT_SAMPLE):
    with open(path, encoding='utf-8') as source:
        entries = object_value(json.load(source), 'defaults').get('sessions')
    if not isinstance(entries, list):
        raise Problem(400, 'invalid_sessions')
    sessions = {}
    for entry in entries:
        entry = object_value(entry, 'session_spec')
        session = identifier(entry.get('session'), 'session')
        revision = identifier(entry.get('premiere_revision'), 'premiere_revision')
        if session in sessions:
            raise Problem(400, 'duplicate_default_session')
        sessions[session] = SessionSpec(session, revision)
    return tuple(sessions.values())


def initialize_sessions(db, path=DEFAULT_SAMPLE):
    defaults = load_default_sessions(path)
    store = SessionStore(db)
    with write_transaction(db):
        for spec in defaults:
            store.insert_missing(spec)
