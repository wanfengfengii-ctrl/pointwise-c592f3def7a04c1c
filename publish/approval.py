from enum import Enum

from publish.coverage import covers_recording


class CoverageDecision(Enum):
    ALLOW = 'allow'
    PENDING = 'pending'
    REFUSED = 'refused'


def decide_offer(length, candidate, confirmed, outstanding, premiered):
    if premiered:
        return CoverageDecision.ALLOW
    known = (*confirmed, candidate)
    if covers_recording(known, length):
        return CoverageDecision.REFUSED
    if covers_recording((*known, *outstanding), length):
        return CoverageDecision.PENDING
    return CoverageDecision.ALLOW
