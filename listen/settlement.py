import sqlite3
from dataclasses import dataclass

from listen.local_store import MobileStore
from service_support import Problem, write_transaction


@dataclass(frozen=True)
class SettlementResult:
    session: str
    permit_id: str
    terminal: dict | None = None

    def response(self):
        if self.terminal is None:
            return {'status': 'pending', 'session': self.session, 'permit_id': self.permit_id}
        return self.terminal


def read_outcome(store, session, permit_id):
    record = store.read_record(session, permit_id)
    return SettlementResult(session, permit_id, record.terminal if record else None)


def settle(store: MobileStore, session, permit_id, lookup):
    pending = SettlementResult(session, permit_id)
    try:
        record = store.read_record(session, permit_id)
        original = lookup(session, permit_id) if record is None else None
        with write_transaction(store.db):
            record = store.read_record(session, permit_id)
            if record is not None:
                if record.terminal is not None:
                    return SettlementResult(session, permit_id, record.terminal)
                permit = record.permit
            elif original is not None:
                permit = original['permit']
            else:
                return pending
            return SettlementResult(session, permit_id, store.commit_unused(permit))
    except sqlite3.OperationalError:
        return pending
    except Problem as exc:
        if exc.status == 503:
            return pending
        raise
