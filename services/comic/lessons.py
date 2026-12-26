"""Turn Kartik's blind ratings into training pairs for the small model.

    python -m services.comic.lessons    # writes .artifacts/comic/data/small_pairs.json

* The targets round decides which written replies are worth copying. A line where neither reply was funny is dropped.
* His answers in the December 9 style test are the best examples there are: his own words, or the reply he picked.
* The model and voice rounds only show which of two weak replies is less bad, so those pairs are marked `rated` and never copied outright.
"""
import json
import re

from . import qwen
from .blind import place, ready, sides
from .data import DATA

OUTPUT = DATA / 'small_pairs.json'


def nameless(text):
    """His name must not reach Kaggle, and a comeback works without it."""
    return re.sub(r'(?:,\s*)?\bKartik\b(?:,(?=\s))?', '', text, flags=re.I).replace('  ', ' ').strip()


def judged(book):
    """Yield (pair, better, worse) for each rated pair. Both are None when neither was funny."""
    for _, pair in ready(book):
        if pair['choice'] == 'neither':
            yield pair, None, None
        elif pair['choice']:
            left, right = sides(book, pair)
            good, bad = (left, right) if pair['choice'] == 'left' else (right, left)
            yield pair, pair['replies'][good], pair['replies'][bad]


def styled(ratings, first):
    """One pair for each reply he turned down. Desktop tool prompts are left out, because code answers those."""
    out = []
    for n, row in enumerate(ratings):
        before = row['previous_turn']
        if not row['chosen_reply'] or row['simulated_tool_state'] or (before and not before['chosen_reply']):
            continue
        history = [nameless(before['prompt']), nameless(before['chosen_reply'])] if before else []
        out += [{'id': first + n, 'kind': 'own words' if row['rating'] == 'rewrite' else 'picked', 'history': history, 'he': row['prompt'],
                 'mode': 'normal', 'live': qwen.intent(row['prompt']) != 'request', 'good': nameless(row['chosen_reply']), 'bad': candidate['text']}
                for candidate in row['candidates'] if candidate['text'] != row['chosen_reply']]
    return out


def lessons(pairs, targets=None, models=(), ratings=()):
    """Apply the rated rounds to the written pairs. `models` holds the rounds that compared generated replies."""
    verdict = {pair['line']: (better, worse) for pair, better, worse in judged(targets)} if targets else {}
    out = []
    for row in pairs:
        better, worse = verdict.get(row['he'], (row['good'], row['bad']))
        if better is None:
            continue
        out.append(dict(row, good=nameless(better), bad=nameless(worse if row['he'] in verdict else row['bad'])))
    first = 1 + max((row['id'] for row in pairs), default=0)
    out += styled(ratings, first)
    first += len(ratings)
    for n, (pair, better, worse) in enumerate(found for book in models for found in judged(book)):
        # A joke he picked can still give a wrong answer, so questions teach nothing here.
        if better is not None and not pair['line'].endswith('?'):
            out.append({'id': first + n, 'kind': 'rated', 'history': [], 'he': pair['line'], 'mode': 'normal',
                        'live': qwen.intent(pair['line']) != 'request', 'good': nameless(better), 'bad': nameless(worse), 'rated': True})
    # The phrases he is tired of must not be taught as good, even inside a reply he picked.
    out = [dict(row, good=qwen.unworn(row['good'])) for row in out]
    out = [row for row in out if not qwen.worn(row['good']) and row['good'] != row['bad']]
    # A rated line gets one pair, however many bad drafts it had before.
    return list({(row['id'], row['good'], row['bad']): row for row in out}.values())


def main():
    def book(name):
        path = place(name)
        return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    style = DATA / 'style_ratings.jsonl'
    ratings = [json.loads(line) for line in style.read_text(encoding='utf-8').splitlines() if line.strip()] if style.exists() else []
    rows = lessons(json.loads((DATA / 'pairs.json').read_text(encoding='utf-8')), book('targets'),
                   [found for found in (book('round1'), book('voice')) if found], ratings)
    OUTPUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"{len(rows)} pairs on {len({r['id'] for r in rows})} lines, {sum(bool(r.get('rated')) for r in rows)} from the generated rounds, "
          f"{len({r['id'] for r in rows if r['kind'] == 'own words'})} lines answered in his own words: {OUTPUT}")


if __name__ == '__main__':
    main()
