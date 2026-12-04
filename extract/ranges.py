from dataclasses import dataclass

from service_support import Problem


@dataclass(frozen=True, order=True)
class BeatRange:
    start: int
    end: int

    @property
    def length(self):
        return self.end - self.start


def validate_range(start, end, length):
    if type(start) is not int or type(end) is not int or not 0 <= start < end <= length:
        raise Problem(400, 'invalid_range')
    return BeatRange(start, end)
