from dataclasses import dataclass

from extract.origins import ExcerptOrigin, verify_origin
from extract.proofs import encode_proof
from listen.receipts import (decode_playback_receipt, encode_playback_receipt, make_playback_receipt,
                             played_outcome, unused_outcome)
from publish.issue_store import OfferRecord
from service_support import Problem, canonical, identifier, object_value


@dataclass(frozen=True)
class VerifiedOrigin:
    origin: ExcerptOrigin
    offer: OfferRecord


def verify_receipt_origin(session, receipt, issues, catalog, revisions):
    if receipt.get('session') != session:
        raise Problem(409, 'receipt_session_conflict')
    request_id = identifier(receipt.get('offer_request'), 'offer_request')
    offer = issues.read_offer(session, request_id)
    if offer is None or offer.channel != receipt.get('channel'):
        raise Problem(409, 'receipt_offer_conflict')
    proof = catalog.read_excerpt(session, offer.excerpt_id)
    verify_origin(revisions, proof.origin, proof.beats)
    if offer.channel == 'web' and offer.state == 'public':
        expected = offer.result['receipt']
    elif offer.channel == 'mobile' and offer.state == 'issued':
        original = decode_playback_receipt(receipt)
        expected = encode_playback_receipt(make_playback_receipt(
            offer.result['permit'], encode_proof(proof), original.play_request,
            station=original.station, handoff_id=original.handoff_id))
    else:
        raise Problem(409, 'receipt_offer_conflict')
    if canonical(expected) != canonical(receipt):
        raise Problem(409, 'receipt_origin_conflict')
    return VerifiedOrigin(proof.origin, offer)


def verify_outcome_binding(session, outcome, issues, catalog, revisions):
    permit = object_value(outcome.get('permit'), 'permit')
    if permit.get('session') != session:
        raise Problem(409, 'receipt_session_conflict')
    permit_id = identifier(permit.get('permit_id'), 'permit_id')
    offer = issues.read_permit(session, permit_id)
    if offer is None or offer.state != 'issued' or canonical(permit) != canonical(offer.result['permit']):
        raise Problem(409, 'outcome_offer_conflict')
    station = outcome.get('station')
    handoff_id = outcome.get('handoff_id')
    if (station is None) != (handoff_id is None):
        raise Problem(400, 'invalid_outcome')
    if station is not None:
        identifier(station, 'station')
        identifier(handoff_id, 'handoff_id')
        if station == 'A':
            raise Problem(409, 'outcome_station_conflict')
    if outcome.get('status') == 'played':
        receipt = object_value(outcome.get('receipt'), 'receipt')
        verified = verify_receipt_origin(session, receipt, issues, catalog, revisions)
        if verified.offer.request_id != offer.request_id or verified.offer.channel != 'mobile':
            raise Problem(409, 'outcome_offer_conflict')
        expected = played_outcome(permit, decode_playback_receipt(receipt))
        if station is not None:
            expected = {**expected, 'station': station, 'handoff_id': handoff_id}
    elif outcome.get('status') == 'unused':
        expected = unused_outcome(permit)
        if station is not None:
            expected = {**expected, 'station': station, 'handoff_id': handoff_id}
    else:
        raise Problem(409, 'unverified_outcome')
    if canonical(outcome) != canonical(expected):
        raise Problem(409, 'outcome_origin_conflict')
    return offer
