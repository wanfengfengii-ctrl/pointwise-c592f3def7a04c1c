import sqlite3
from dataclasses import dataclass

from handoff.service import guard_ordinary_access
from handoff.store import HandoffStore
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


def settle(store: MobileStore, session, permit_id, lookup, station=None):
    pending = SettlementResult(session, permit_id)
    try:
        with write_transaction(store.db):
            record = store.read_record(session, permit_id)
            # Only consult the issuer when this stand has no local permit fact.
            original = lookup(session, permit_id) if record is None else None
            if station is not None:
                guard_ordinary_access(MobileStore(store.db), HandoffStore(store.db),
                                      station, session, permit_id)
            record = store.read_record(session, permit_id)
            if record is not None:
                if record.terminal is not None:
                    return SettlementResult(session, permit_id, record.terminal)
                permit = record.permit
            elif original is not None:
                permit = original['permit']
            else:
                return pending
            handoff = HandoffStore(store.db).read_by_permit(session, permit_id) if station is not None else None
            if handoff is not None:
                journal = HandoffStore(store.db).read_journal_record(session, handoff.handoff_id)
                if journal is not None:
                    handoff = journal
            if handoff is None and station is not None and station != 'A':
                handoff = next((item for item in HandoffStore(store.db).read_journal_all().values()
                                if item['permit_id'] == permit_id and item['session'] == session
                                and item['state'] == 'picked'), None)
            if handoff is not None and handoff.state == 'picked' and handoff.origin_station != station:
                terminal = store.commit_unused(permit, station=station, handoff_id=handoff.handoff_id)
            else:
                terminal = store.commit_unused(permit)
            return SettlementResult(session, permit_id, terminal)
    except sqlite3.OperationalError:
        return pending
    except Problem as exc:
        if exc.status == 503:
            return pending
        raise
