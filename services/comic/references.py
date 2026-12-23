"""Pick one film, show, cricket, meme or daily-life reference that fits what he said. The model invents them otherwise."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import time

from services.comic import HOME

NOTES = Path(__file__).with_name('references.txt')
TRENDING = HOME / 'trending.json'
QUIET = 2  # Replies without a reference after each one that had it.


def cue_pattern(cue):
    return re.compile(r'(?<!\w)' + re.escape(cue.lstrip('~')).replace(r'\*', r"[\w'-]*") + r'(?!\w)')


def note(cues, name, fact):
    return {'id': hashlib.sha256(f'{name}|{fact}'.encode()).hexdigest()[:12], 'name': name, 'fact': fact, 'cues': [cue.strip().lower() for cue in cues]}


@lru_cache(maxsize=2)
def _permanent(_modified):
    rows = (line.split(' | ') for line in NOTES.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#'))
    return [note(row[0].split(','), row[1].strip(), row[2].strip()) for row in rows if len(row) == 3]


@lru_cache(maxsize=2)
def _trending(_modified):
    try:
        items = json.loads(TRENDING.read_text(encoding='utf-8'))['items']
        return [{**note(item['cues'], item['name'], item['fact']), 'until': item['until']} for item in items]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def modified(path):
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


@lru_cache(maxsize=2)
def _index(permanent, trending):
    notes = _permanent(permanent) + (_trending(trending) if trending else [])
    shared = Counter(cue for item in notes for cue in set(item['cues']))
    return [(item, [(cue_pattern(cue), len(cue.split()) + 1 / shared[cue] - .9 * cue.startswith('~')) for cue in item['cues']]) for item in notes]


def used(turns):
    """The reference in each finished reply, oldest first, or None."""
    found = []
    for turn in turns:
        if turn['status'] == 'complete':
            context = json.loads(turn['request'].get('provenance') or '{}').get('context') or {}
            found.append(context.get('reference'))
    return found


# He wants an answer to these, not a film.
REAL_QUESTION = re.compile(r"(?:so |and |hey |figgy )*(?:who|what|when|where|which|how (?:many|much|far|old|long|tall|do))\b.*", re.I)


def pick(text, turns=(), now=None):
    """Return the best-fitting note, or None. The same message and history always give the same note."""
    text = text.lower().replace('’', "'")
    recent = used(turns)
    if any(recent[-QUIET:]) or REAL_QUESTION.fullmatch(text.strip()):
        return None
    now = time.time() if now is None else now
    best = []
    for item, cues in _index(modified(NOTES), modified(TRENDING)):
        if item['id'] in recent or item.get('until', now) < now:
            continue
        score = max((weight for pattern, weight in cues if pattern.search(text)), default=0)
        if score:
            best.append((score, item))
    if not best:
        return None
    top = max(score for score, _ in best)
    # Close matches take turns, so one topic does not always bring up the same film.
    close = [item for score, item in best if score >= top - .5]
    return min(close, key=lambda item: hashlib.sha256(f'{text}|{len(recent)}|{item["id"]}'.encode()).digest())
