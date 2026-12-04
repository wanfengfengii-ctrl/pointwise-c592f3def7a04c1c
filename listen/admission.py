from listen.local_store import MobileStore
from service_support import Problem, canonical, identifier, write_transaction


def validate_pickup(permit, proof, original):
    if original is None:
        raise Problem(404, 'permit_not_found')
    if canonical(permit) != canonical(original['permit']) or canonical(proof) != canonical(original['proof']):
        raise Problem(409, 'pickup_binding_conflict')


def pickup(store: MobileStore, permit, proof, lookup):
    session = identifier(permit.get('session'), 'session')
    permit_id = identifier(permit.get('permit_id'), 'permit_id')
    existing = store.read_record(session, permit_id)
    original = lookup(session, permit_id) if existing is None else None
    with write_transaction(store.db):
        record = store.read_record(session, permit_id)
        if record is not None:
            if record.phase == 'unused':
                raise Problem(409, 'permit_settled_unused')
            original = {'permit': record.permit, 'proof': record.proof}
        validate_pickup(permit, proof, original)
        if record is None:
            store.store_pickup(original['permit'], original['proof'])
    return {'status': 'picked', 'session': session, 'permit_id': permit_id}
