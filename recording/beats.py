from dataclasses import dataclass

from service_support import Problem


@dataclass(frozen=True)
class Beat:
    index: int
    text: str


def validate_beats(value):
    if not isinstance(value, list) or not value:
        raise Problem(400, 'invalid_beats')
    beats = []
    for index, item in enumerate(value):
        if not isinstance(item, dict) or type(item.get('index')) is not int or item['index'] != index:
            raise Problem(400, 'noncontinuous_beats')
        text = item.get('text')
        if not isinstance(text, str) or not text.strip():
            raise Problem(400, 'invalid_beat_text')
        try:
            text.encode('utf-8')
        except UnicodeEncodeError as exc:
            raise Problem(400, 'invalid_beat_text') from exc
        beats.append(Beat(index, text))
    return tuple(beats)
