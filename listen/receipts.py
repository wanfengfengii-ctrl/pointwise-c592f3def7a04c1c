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


def make_playback_receipt(permit, proof, play_request):
    session = permit['session']
    permit_id = permit['permit_id']
    return PlaybackReceipt(
        receipt_id=stable_id('p', session, permit_id, play_request), session=session,
        revision=permit['revision'], frozen_id=permit['frozen_id'], excerpt_id=permit['excerpt_id'],
        start=permit['start'], end=permit['end'], beats=proof['beats'], permit_id=permit_id,
        offer_request=permit['offer_request'], play_request=play_request,
    )


def encode_playback_receipt(receipt):
    return asdict(receipt)


def decode_playback_receipt(data):
    data = object_value(data, 'receipt')
    try:
        receipt = PlaybackReceipt(**data)
    except TypeError as exc:
        raise Problem(400, 'invalid_receipt') from exc
    for field in ('receipt_id', 'session', 'revision', 'frozen_id', 'excerpt_id', 'permit_id', 'offer_request', 'play_request'):
        identifier(getattr(receipt, field), field)
    if receipt.channel != 'mobile' or type(receipt.start) is not int or type(receipt.end) is not int:
        raise Problem(400, 'invalid_receipt')
    if not isinstance(receipt.beats, list):
        raise Problem(400, 'invalid_receipt')
    return receipt


def played_outcome(permit, receipt):
    return {'status': 'played', 'permit': permit, 'receipt': encode_playback_receipt(receipt)}


def unused_outcome(permit):
    return {'status': 'unused', 'permit': permit, 'settlement_id': stable_id('u', permit['session'], permit['permit_id'])}
