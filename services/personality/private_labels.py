"""Use a feature label in place of the journal's private service name."""

from functools import lru_cache
import json
from pathlib import Path
import re


LABEL_FILE = Path(__file__).resolve().parents[2] / '.neuron-dj' / 'private-labels.json'
_SEPARATORS = r'[.\s_-]+'


def _compile_label(label):
    if not isinstance(label, str) or not 2 <= len(label.strip()) <= 80:
        return None, None
    label = label.strip()
    if not label[0].isalnum() or not label[-1].isalnum():
        return None, None

    def pattern(value):
        return r'[.\s_-]*'.join(re.escape(part) for part in re.split(_SEPARATORS, value))

    prefixes = '|'.join(pattern(label[:end]) for end in range(len(label), 0, -1))
    return (re.compile(r'\b' + pattern(label) + r'\b', re.IGNORECASE),
            re.compile(r'\b(?:' + prefixes + r')\Z', re.IGNORECASE))


@lru_cache(maxsize=1)
def _label_patterns():
    try:
        config = json.loads(LABEL_FILE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, None
    return _compile_label(config.get('label')) if isinstance(config, dict) else (None, None)


def hide_private_name(text):
    name, _ = _label_patterns()
    return name.sub('journal', text) if name else text


class PrivateNameStream:
    def __init__(self):
        self.pending = ''

    def feed(self, delta):
        text = self.pending + delta
        _, pending = _label_patterns()
        prefix = pending.search(text) if pending else None
        end = prefix.start() if prefix else len(text)
        self.pending = text[end:]
        return hide_private_name(text[:end])

    def finish(self):
        text = hide_private_name(self.pending)
        self.pending = ''
        return text
