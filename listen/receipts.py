from dataclasses import asdict, dataclass

from service_support import Problem, identifier, object_value, stable_id


@dataclass(frozen=True)
class PlaybackReceipt:
    receipt_id: str
    session: str
    revision: str
    frozen_id: str
    excerpt_id: str
    start: int
    end: int
    beats: list
    permit_id: str
    offer_request: str
    play_request: str
    channel: str = 'mobile'
    station: str | None = None
    handoff_id: str | None = None


def make_playback_receipt(permit, proof, play_request, station=None, handoff_id=None):
    session = permit['session']
    permit_id = permit['permit_id']
    receipt = PlaybackReceipt(
        receipt_id=stable_id('p', session, permit_id, play_request), session=session,
        revision=permit['revision'], frozen_id=permit['frozen_id'], excerpt_id=permit['excerpt_id'],
        start=permit['start'], end=permit['end'], beats=proof['beats'], permit_id=permit_id,
        offer_request=permit['offer_request'], play_request=play_request,
    )
    if station is not None and handoff_id is not None:
        object.__setattr__(receipt, 'station', station)
        object.__setattr__(receipt, 'handoff_id', handoff_id)
    return receipt


def encode_playback_receipt(receipt):
    data = asdict(receipt)
    if data['station'] is None:
        del data['station']
        del data['handoff_id']
    return data


def decode_playback_receipt(data):
    data = object_value(data, 'receipt')
    station = data.get('station')
    handoff_id = data.get('handoff_id')
    known = {**data}
    if station is None and handoff_id is None:
        known.pop('station', None)
        known.pop('handoff_id', None)
    try:
        receipt = PlaybackReceipt(**known)
    except TypeError as exc:
        raise Problem(400, 'invalid_receipt') from exc
    for field in ('receipt_id', 'session', 'revision', 'frozen_id', 'excerpt_id', 'permit_id', 'offer_request', 'play_request'):
        identifier(getattr(receipt, field), field)
    if receipt.channel != 'mobile' or type(receipt.start) is not int or type(receipt.end) is not int:
        raise Problem(400, 'invalid_receipt')
    if not isinstance(receipt.beats, list):
        raise Problem(400, 'invalid_receipt')
    if (receipt.station is None) != (receipt.handoff_id is None):
        raise Problem(400, 'invalid_receipt')
    if receipt.station is not None:
        identifier(receipt.station, 'station')
        identifier(receipt.handoff_id, 'handoff_id')
    return receipt


def played_outcome(permit, receipt):
    return {'status': 'played', 'permit': permit, 'receipt': encode_playback_receipt(receipt)}


def unused_outcome(permit, station=None, handoff_id=None):
    outcome = {'status': 'unused', 'permit': permit,
               'settlement_id': stable_id('u', permit['session'], permit['permit_id'])}
    if station is not None and handoff_id is not None:
        outcome['station'] = station
        outcome['handoff_id'] = handoff_id
    return outcome
