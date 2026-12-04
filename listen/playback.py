from handoff.service import guard_ordinary_access
from handoff.store import HandoffStore
from listen.local_store import MobileStore
from listen.receipts import make_playback_receipt, played_outcome
from service_support import Problem, write_transaction


def play(store: MobileStore, session, permit_id, request_id, station=None):
    with write_transaction(store.db):
        receipt = store.read_play_receipt(session, request_id)
        if receipt is not None and receipt.permit_id != permit_id:
            raise Problem(409, 'play_request_conflict')
        record = store.read_record(session, permit_id)
        if receipt is not None:
            return played_outcome(record.permit, receipt)
        if station is not None:
            guard_ordinary_access(MobileStore(store.db), HandoffStore(store.db), station, session, permit_id)
            record = store.read_record(session, permit_id)
        if record is None:
            raise Problem(409, 'permit_not_picked_up')
        if record.phase == 'unused':
            raise Problem(409, 'permit_settled_unused')
        if record.phase == 'played':
            raise Problem(409, 'permit_already_played')
        handoff = HandoffStore(store.db).read_by_permit(session, permit_id) if station is not None else None
        if handoff is not None:
            journal = HandoffStore(store.db).read_journal_record(session, handoff.handoff_id)
            if journal is not None:
                handoff = journal
        if handoff is None and station is not None and station != 'A':
            handoff = next((item for item in HandoffStore(store.db).read_journal_all().values()
                            if item['permit_id'] == permit_id and item['session'] == session
                            and item['state'] == 'picked'), None)
            if handoff is not None:
                handoff = type('JournalHandoff', (), handoff)()
        if handoff is not None and handoff.state == 'picked' and handoff.origin_station != station:
            receipt = make_playback_receipt(record.permit, record.proof, request_id,
                                            station=station, handoff_id=handoff.handoff_id)
        else:
            receipt = make_playback_receipt(record.permit, record.proof, request_id)
        return store.commit_play(record, receipt)
