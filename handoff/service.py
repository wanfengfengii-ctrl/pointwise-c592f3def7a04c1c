from handoff.store import (HandoffRecord, HandoffStore, build_handoff, sign_handoff,
                           verify_handoff_signature)
from listen.local_store import MobileStore
from service_support import PendingResult, Problem, canonical, identifier, object_value, write_transaction


class CancelAmbiguous(PendingResult):
    def __init__(self, session, permit_id, request_id):
        super().__init__('cancel_pending')
        self.session = session
        self.permit_id = permit_id
        self.request_id = request_id

    def response(self):
        return {'status': 'pending', 'session': self.session, 'permit_id': self.permit_id,
                'request_id': self.request_id}


def _require_local_picked(store: MobileStore, session, permit_id):
    record = store.read_record(session, permit_id)
    if record is None:
        raise Problem(404, 'permit_not_found')
    if record.terminal is not None:
        raise Problem(409, 'permit_already_final')
    return record


def start_handoff(mobile: MobileStore, handoffs: HandoffStore, station,
                  session, permit_id, request_id, cutoff):
    with write_transaction(mobile.db):
        existing_request = handoffs.read_by_request(session, request_id)
        if existing_request is not None:
            if existing_request.permit_id != permit_id:
                raise Problem(409, 'handoff_request_conflict')
            return {'status': existing_request.state, 'handoff_id': existing_request.handoff_id,
                    'handoff': existing_request.handoff, 'cancel_cutoff': cutoff}
        local = _require_local_picked(mobile, session, permit_id)
        previous = handoffs.read_by_permit(session, permit_id)
        if previous is not None:
            if previous.request_id != request_id:
                raise Problem(409, 'handoff_request_conflict')
            if previous.state == 'cancelled':
                # A single original permit can only ever sign one handoff out.
                raise Problem(409, 'handoff_closed')
            if previous.state == 'picked':
                raise Problem(409, 'handoff_already_picked')
            return {'status': 'offered', 'handoff_id': previous.handoff_id,
                    'handoff': previous.handoff, 'cancel_cutoff': cutoff}
        handoff = build_handoff(local, request_id, station)
        handoff['signature'] = sign_handoff(handoffs.db, handoff)
        handoffs.insert(HandoffRecord(
            handoff['handoff_id'], session, permit_id, request_id, 'offered', station, handoff))
    return {'status': 'offered', 'handoff_id': handoff['handoff_id'], 'handoff': handoff,
            'cancel_cutoff': cutoff}


def _same_identity(left, right):
    fields = ('handoff_id', 'session', 'permit_id', 'permit', 'proof', 'origin_station', 'signature')
    return all(canonical(left[field]) == canonical(right[field]) for field in fields)


def pickup_handoff(mobile: MobileStore, handoffs: HandoffStore, station, handoff_value):
    handoff = object_value(handoff_value, 'handoff')
    verify_handoff_signature(handoffs.db, handoff)
    session = identifier(handoff.get('session'), 'session')
    permit_id = identifier(handoff.get('permit_id'), 'permit_id')
    handoff_id = identifier(handoff.get('handoff_id'), 'handoff_id')
    if handoff.get('origin_station') == station:
        raise Problem(409, 'handoff_station_conflict')
    with write_transaction(mobile.db):
        record = handoffs.read_by_id(session, handoff_id)
        if record is None:
            # The shared deployment journal carries the issuer-side fact even
            # when this stand has no local row yet.
            record = handoffs.read_journal_record(session, handoff_id)
            if record is None:
                if mobile.read_record(session, permit_id) is not None:
                    raise Problem(409, 'handoff_station_conflict')
                raise Problem(409, 'handoff_cancelled')
        if not _same_identity(record.handoff, handoff):
            raise Problem(409, 'handoff_binding_conflict')
        if record.state == 'cancelled':
            raise Problem(409, 'handoff_cancelled')
        if record.state == 'offered':
            handoffs.transition(session, handoff_id, 'offered', 'picked')
            record = handoffs.read_journal_record(session, handoff_id)
        if mobile.read_record(session, permit_id) is None:
            mobile.store_pickup(record.handoff['permit'], record.handoff['proof'])
        # Mirror the accepted fact locally so the qualification survives restart.
        handoffs.mirror_picked(record)
    return {'status': 'picked', 'permit_id': permit_id, 'handoff_id': handoff_id}


def cancel_handoff(mobile: MobileStore, handoffs: HandoffStore,
                   session, permit_id, request_id, cutoff):
    with write_transaction(mobile.db):
        handoff = handoffs.read_by_request(session, request_id)
        if handoff is None or handoff.permit_id != permit_id:
            raise Problem(404, 'handoff_not_found')
        # The shared journal is authoritative for B's pickup, even if A only
        # holds its own local offered row.
        journal_record = handoffs.read_journal_record(session, handoff.handoff_id)
        if journal_record is not None and journal_record.state == 'picked':
            raise Problem(409, 'handoff_already_picked')
        if handoff.state == 'cancelled':
            return {'status': 'cancelled', 'permit_id': permit_id,
                    'handoff_id': handoff.handoff_id}
        if handoff.state == 'picked':
            raise Problem(409, 'handoff_already_picked')
        if cutoff == 'offer':
            raise Problem(409, 'handoff_cancel_closed')
        try:
            handoffs.transition(session, handoff.handoff_id, 'offered', 'cancelled')
        except Problem:
            # The state change could not be durably confirmed; the operator
            # must repeat the same request to learn the final result.
            raise CancelAmbiguous(session, permit_id, request_id)
    return {'status': 'cancelled', 'permit_id': permit_id, 'handoff_id': handoff.handoff_id}


def handoff_status(mobile: MobileStore, handoffs: HandoffStore, station, session, permit_id):
    handoff = handoffs.read_by_permit(session, permit_id)
    if handoff is None:
        for entry in handoffs.read_journal_all().values():
            if entry['permit_id'] == permit_id and entry['session'] == session:
                handoff = HandoffRecord(entry['handoff_id'], session, permit_id,
                                        entry['request_id'], entry['state'],
                                        entry['origin_station'], entry['handoff'])
                break
    local = mobile.read_record(session, permit_id)
    facts = {'station': station, 'session': session, 'permit_id': permit_id}
    if local is not None:
        facts['local_phase'] = local.phase
        if local.terminal is not None:
            facts['terminal'] = local.terminal
    if handoff is None:
        if local is None:
            raise Problem(404, 'handoff_not_found')
        return facts
    facts['handoff_id'] = handoff.handoff_id
    facts['handoff_state'] = handoff.state
    facts['origin_station'] = handoff.origin_station
    return facts


def guard_ordinary_access(mobile: MobileStore, handoffs: HandoffStore,
                          station, session, permit_id):
    handoff = handoffs.read_by_permit(session, permit_id)
    if handoff is None and station != 'A':
        for entry in handoffs.read_journal_all().values():
            if entry['permit_id'] == permit_id and entry['session'] == session:
                handoff = HandoffRecord(entry['handoff_id'], session, permit_id,
                                        entry['request_id'], entry['state'],
                                        entry['origin_station'], entry['handoff'])
                break
    # The shared journal is authoritative when a local row is stale after restart.
    if handoff is not None:
        journal_record = handoffs.read_journal_record(session, handoff.handoff_id)
        if journal_record is not None:
            handoff = journal_record
    local = mobile.read_record(session, permit_id)
    if station != 'A':
        # The backup stand only holds a premiere qualification via a picked handoff.
        if handoff is None or handoff.state != 'picked' or handoff.origin_station == station:
            raise Problem(409, 'ordinary_pickup_unavailable')
        if local is None:
            raise Problem(409, 'ordinary_pickup_unavailable')
        return
    if handoff is None or handoff.state == 'cancelled':
        return
    if handoff.state == 'offered':
        raise Problem(409, 'handoff_pending')
    raise Problem(409, 'handoff_station_conflict')
