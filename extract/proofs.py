from dataclasses import asdict, dataclass

from extract.origins import ExcerptOrigin
from extract.ranges import BeatRange, validate_range
from recording.beats import Beat
from recording.revisions import FrozenRecording
from service_support import stable_id


@dataclass(frozen=True)
class ExcerptProof:
    excerpt_id: str
    origin: ExcerptOrigin
    beats: tuple[Beat, ...]


def build_proof(recording: FrozenRecording, start, end):
    span = validate_range(start, end, len(recording.beats))
    origin = ExcerptOrigin(recording.session, recording.revision, recording.frozen_id, span)
    excerpt_id = stable_id('x', recording.frozen_id, span.start, span.end)
    return ExcerptProof(excerpt_id, origin, recording.beats[span.start:span.end])


def encode_proof(proof):
    origin = proof.origin
    return {
        'excerpt_id': proof.excerpt_id,
        'session': origin.session,
        'revision': origin.revision,
        'frozen_id': origin.frozen_id,
        'start': origin.span.start,
        'end': origin.span.end,
        'beats': [asdict(beat) for beat in proof.beats],
    }


def decode_stored_proof(value):
    origin = ExcerptOrigin(value['session'], value['revision'], value['frozen_id'], BeatRange(value['start'], value['end']))
    return ExcerptProof(value['excerpt_id'], origin, tuple(Beat(**beat) for beat in value['beats']))
