from extract.ranges import BeatRange


def merge_ranges(ranges):
    merged = []
    for span in sorted(ranges):
        if merged and span.start <= merged[-1].end:
            tail = merged[-1]
            merged[-1] = BeatRange(tail.start, max(tail.end, span.end))
        else:
            merged.append(span)
    return tuple(merged)


def covered_beats(ranges):
    return sum(span.length for span in merge_ranges(ranges))


def covers_recording(ranges, length):
    return covered_beats(ranges) == length
