"""Compare the trained 8B with the untrained one, from the versions.json that humor_train wrote.

    python -m services.comic.humor_compare facts versions.json            # tools, swearing, copying and held-out loss
    python -m services.comic.humor_compare sheet versions.json 2          # jokes of versions 0 and 2, or 0 and 2+push, shuffled
    python -m services.comic.humor_compare score versions.json 2 marks    # marks: a file of sheet numbers that are good jokes

The sheet never says which version wrote a reply. Mark it before running `score`.
"""
import argparse
import collections
import json
from pathlib import Path
import random
import re

from . import qwen
from .blind import chance
from .humor_set import SOURCE, heat, runs

CALL = re.compile(r'<tool_call>\s*(\{.*?\})\s*(?:</tool_call>|$)', re.S)
JOKES = ('roast', 'trash talk', 'dark humor', 'chat')


def tidy(reply):
    """Clean a raw reply the way the app does before speaking it."""
    return qwen.one_question(qwen.unworn(qwen.unquoted(reply.replace('\n', ' '))))


def name(version):
    """"2" is pass 2, "2+push" is pass 2 with the steering push."""
    return f"{version['epoch']}{'+push' if version.get('steered') else ''}"


def tool_call(text):
    """Return the tool call in a raw reply, or None."""
    found = CALL.search(text)
    try:
        call = json.loads(found[1]) if found else None
    except ValueError:
        return None
    return call if isinstance(call, dict) and call.get('name') in qwen.TOOL_NAMES and isinstance(call.get('arguments'), dict) else None


def facts(version, known, score):
    """Everything that can be counted without judging a joke. `score` checks the tool calls. Requests the desktop parser handles
    never reach the model, so they are left out."""
    lines = version['replies']
    jokes = [tidy(r) for t in lines if t['kind'] in JOKES for r in t['replies']]
    calls = {text: call for text, reply in version['tools'].items() if (call := tool_call(reply))}
    rows = [row for holdout in (False, True) for row in score(calls, holdout) if row['by'] == 'model']
    wanted, chat = [r for r in rows if r['expect']], [r for r in rows if not r['expect']]
    return {'version': name(version), 'held-out loss': version['held-out loss'],
            'tool requests': f"{sum(r['ok'] for r in wanted)}/{len(wanted)}", 'chat left alone': f"{sum(r['ok'] for r in chat)}/{len(chat)}",
            'average words': round(sum(len(r.split()) for r in jokes) / len(jokes), 1),
            'over 30 words': sum(len(r.split()) > 30 for r in jokes),
            'heat': dict(sorted(collections.Counter(map(heat, jokes)).items())),
            'share 5 words with a training reply': f'{sum(bool(runs(r) & known) for r in jokes)}/{len(jokes)}'}


def sheet(versions, other, seed='sheet'):
    """Return shuffled [version, line, reply] rows. Lines stay together so that replies can be weighed against each other."""
    chosen, out = [next(v for v in versions if name(v) == n) for n in ('0', other)], []
    for at, line in enumerate(chosen[0]['replies']):
        if line['kind'] in JOKES + ('question',):
            rows = [(name(v), at, tidy(r)) for v in chosen for r in v['replies'][at]['replies']]
            random.Random(f'{seed}{at}').shuffle(rows)
            out += rows
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=('facts', 'sheet', 'score'))
    parser.add_argument('versions', type=Path)
    parser.add_argument('other', nargs='?', help='2 for pass 2, 2+push for pass 2 with steering')
    parser.add_argument('marks', type=Path, nargs='?')
    args = parser.parse_args()
    versions = json.loads(args.versions.read_text(encoding='utf-8'))
    if args.step == 'facts':
        from scripts.pilot_comic_tools import score
        rows = [json.loads(line) for line in (SOURCE / 'humor_set.jsonl').read_text(encoding='utf-8').splitlines()]
        known = set().union(*(runs(r['reply']) for r in rows if 'reply' in r))
        for version in versions:
            print(json.dumps(facts(version, known, score), indent=1))
        return
    rows, lines = sheet(versions, args.other), versions[0]['replies']
    if args.step == 'sheet':
        last = None
        for n, (_, at, reply) in enumerate(rows):
            if at != last:
                print(f"\n[{lines[at]['kind']}] " + ' // '.join([*lines[at]['history'], lines[at]['he']]))
                last = at
            print(f'  {n}. {reply}')
        return
    good = {int(n) for n in re.findall(r'\d+', args.marks.read_text(encoding='utf-8'))}
    totals, by_line = collections.Counter(), collections.defaultdict(collections.Counter)
    for n, (who, at, _) in enumerate(rows):
        totals[lines[at]['kind'], who, n in good] += 1
        by_line[at][who] += n in good
    for kind in (*JOKES, 'question'):
        print(f'{kind:11}', *(f"version {e}: {totals[kind, e, True]}/{totals[kind, e, True] + totals[kind, e, False]}" for e in ('0', args.other)), sep='  ')
    better = sum(found[args.other] > found['0'] for found in by_line.values())
    worse = sum(found[args.other] < found['0'] for found in by_line.values())
    print(f'Trained better on {better} lines, worse on {worse}, level on {len(by_line) - better - worse}.',
          f'Equal models would differ this much {chance(better, worse):.0%} of the time.')


if __name__ == '__main__':
    main()
