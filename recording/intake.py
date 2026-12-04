from recording.beats import validate_beats
from recording.premiere_copy import SessionStore
from recording.revisions import RevisionStore
from service_support import identifier, write_transaction


def freeze(db, payload):
    session = identifier(payload.get('session'), 'session')
    revision = identifier(payload.get('revision'), 'revision')
    beats = validate_beats(payload.get('beats'))
    with write_transaction(db):
        SessionStore(db).read_session(session)
        recording = RevisionStore(db).freeze_revision(session, revision, beats)
        return recording.summary()
