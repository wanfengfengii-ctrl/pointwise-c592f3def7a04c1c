from dataclasses import dataclass

from extract.ranges import BeatRange, validate_range
from recording.revisions import RevisionStore
from service_support import Problem


@dataclass(frozen=True)
class ExcerptOrigin:
    session: str
    revision: str
    frozen_id: str
    span: BeatRange


def read_origin_beats(revisions: RevisionStore, origin: ExcerptOrigin):
    recording = revisions.read_frozen(origin.session, origin.frozen_id)
    if recording.revision != origin.revision:
        raise Problem(409, 'origin_revision_conflict')
    span = validate_range(origin.span.start, origin.span.end, len(recording.beats))
    return recording.beats[span.start:span.end]


def verify_origin(revisions, origin, beats):
    if read_origin_beats(revisions, origin) != beats:
        raise Problem(409, 'origin_content_conflict')
