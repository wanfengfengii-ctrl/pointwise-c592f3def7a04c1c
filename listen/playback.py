from listen.local_store import MobileStore
from listen.receipts import make_playback_receipt, played_outcome
from service_support import Problem, write_transaction


def play(store: MobileStore, session, permit_id, request_id):
    with write_transaction(store.db):
        receipt = store.read_play_receipt(session, request_id)
        if receipt is not None and receipt.permit_id != permit_id:
            raise Problem(409, 'play_request_conflict')
        record = store.read_record(session, permit_id)
        if receipt is not None:
            return played_outcome(record.permit, receipt)
        if record is None:
            raise Problem(409, 'permit_not_picked_up')
        if record.phase == 'unused':
            raise Problem(409, 'permit_settled_unused')
        if record.phase == 'played':
            raise Problem(409, 'permit_already_played')
        receipt = make_playback_receipt(record.permit, record.proof, request_id)
        return store.commit_play(record, receipt)
