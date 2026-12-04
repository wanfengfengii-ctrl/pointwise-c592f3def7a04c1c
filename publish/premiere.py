from publish.issue_store import IssueStore
from recording.premiere_copy import SessionStore
from recording.revisions import RevisionStore
from service_support import write_transaction


def premiere(db, session, frozen_id):
    with write_transaction(db):
        SessionStore(db).require_premiere_copy(RevisionStore(db), session, frozen_id)
        IssueStore(db).record_premiere(session, frozen_id)
        return {'status': 'premiered', 'session': session, 'frozen_id': frozen_id}
