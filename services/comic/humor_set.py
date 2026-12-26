"""Turn the written humor lines into checked training records. The plan is in docs/HUMOR_DATASET_PLAN.md.

    python -m services.comic.humor_set    # reads .artifacts/comic/humor_set/*.txt, writes humor_set.jsonl beside them

Each text file has "# style" headings and one record per line:

    he says => Figgy replies
    he said >> Figgy replied >> he says => Figgy replies
    request => tool_name {"argument": "value"}        (under "# tool")

The command lists every record that breaks a rule and exits with an error if there are any.
"""
import collections
import json
from pathlib import Path
import re
import sys

from . import corpus, qwen
from .data import DATA
from services.personality.crisis import is_crisis

ROOT = Path(__file__).resolve().parents[2]
SOURCE = DATA.parent / 'humor_set'
PILOT = DATA.parent / 'pilot' / 'pilot_50.jsonl'
HUMOR = {'roast', 'trash talk', 'dark humor', 'chat', 'roast me'}
STYLES = HUMOR | {'question', 'serious', 'tool'}
STRONG = re.compile(r'fuck', re.I)
MILD = re.compile(corpus.MILD.pattern + r'|\b(?:muppet|arse\w*|sod|god-?damn)\b', re.I)
# The easiest joke shape to overuse.
CONTRAST = re.compile(r"\b(?:not|isn't|wasn't|aren't|don't)\b[^.?!]*[,.] (?:that's|it's|they're|you're|it was|they) ", re.I)
WORDS = {'normal': 30, 'long': 40}


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower().replace('’', "'"))


def runs(text, size=5):
    found = words(text)
    return {tuple(found[i:i + size]) for i in range(len(found) - size + 1)}


def heat(text):
    return 3 if STRONG.search(text) else 2 if MILD.search(text) else 1


def parse(text, name=''):
    """Yield one record per line of a source file."""
    style = None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith('#'):
            style = line[1:].strip()
            if style not in STYLES:
                raise ValueError(f'{name}:{number}: unknown style {style!r}')
        elif line:
            said, arrow, reply = line.partition(' => ')
            *history, he = said.split(' >> ')
            if not arrow or not style or len(history) % 2:
                raise ValueError(f'{name}:{number}: cannot read {line!r}')
            row = {'style': style, 'history': history, 'he': he}
            if style == 'tool':
                tool, _, arguments = reply.partition(' ')
                row.update(tool=tool, arguments=json.loads(arguments or '{}'))
            else:
                level = heat(reply)
                row.update(heat=level, mode='trash talk' if level > 1 else 'normal', reply=reply)
            yield row


def reserved():
    """Messages kept for testing. Training on them would make the tests meaningless."""
    here = Path(__file__).parent
    lines = [line for path in here.glob('*_lines.txt') for line in path.read_text(encoding='utf-8').splitlines() if line[:1] != '#']
    lines += (here / 'lines.txt').read_text(encoding='utf-8').partition('[test]')[2].splitlines()
    for path in (ROOT / 'apps/figgy-desktop/tests').glob('vague-*.json'):
        lines += [row['text'] for row in json.loads(path.read_text(encoding='utf-8'))]
    return [set(words(line.split(' // ')[-1])) for line in lines if line.strip()]


def alike(a, b):
    return len(a & b) / max(1, len(a | b)) >= .75


def check(rows, kept_back=()):
    """Return (record number, problem) for everything that breaks a rule of the plan."""
    out, replies, seen = [], {}, {}
    tools = {t['function']['name']: t['function']['parameters'] for t in qwen.TOOLS}
    for n, row in enumerate(rows):
        he = tuple(words(' '.join([*row['history'], row['he']])))
        if he in seen:
            out.append((n, f'same message as {seen[he]}'))
        seen[he] = n
        said = set(words(row['he']))
        if any(alike(said, test) for test in kept_back):
            out.append((n, 'too close to a test line'))
        if row['style'] == 'tool':
            schema = tools.get(row['tool'])
            if not schema or set(row['arguments']) - set(schema['properties']) or set(schema.get('required', [])) - set(row['arguments']):
                out.append((n, 'does not fit the tool'))
            if qwen.intent(row['he']) == 'talk':
                out.append((n, 'the app reads this as plain talk'))
            continue
        reply, joke = row['reply'], row['style'] in HUMOR
        if len(reply.split()) > WORDS['normal' if joke else 'long']:
            out.append((n, f'{len(reply.split())} words'))
        if qwen.worn(reply):
            out.append((n, 'worn phrase'))
        if re.search(r"you(?:'re| are) the (?:first|only) (?:person|one)|[—–*]", reply, re.I):
            out.append((n, 'stock opening, dash or asterisk'))
        if joke and row['style'] != 'roast me' and qwen.intent(row['he']) == 'request':
            out.append((n, 'the app reads this as a tool request'))
        if joke and (qwen.TROUBLE.search(row['he']) or qwen.SAD.search(row['he']) or qwen.NO_JOKES.search(row['he'])):
            out.append((n, 'the app reads this as sad'))
        if is_crisis(row['he']):
            out.append((n, 'the app answers this with the helpline reply'))
        if row['style'] == 'serious' and row['heat'] > 1:
            out.append((n, 'swearing in a serious reply'))
        for name in ('SLURS', 'POLITICS', 'SEXUAL', 'THREAT'):
            if found := getattr(corpus, name).search(reply):
                out.append((n, f'{name.lower()}: {found[0]}'))
        # Kind and factual replies share ordinary phrases, so only a long match counts there.
        shared = runs(reply, 5 if joke else 9)
        for run in shared:
            if run in replies and replies[run] != n:
                out.append((n, f'shares "{" ".join(run)}" with {replies[run]}'))
                break
        replies.update(dict.fromkeys(shared, n))
    jokes = [(n, row['reply']) for n, row in enumerate(rows) if row['style'] in HUMOR]
    most = max(2, round(.005 * len(jokes)))
    opened = collections.defaultdict(list)
    for n, reply in jokes:
        opened[tuple(words(reply)[:3])].append(n)
    out += [(found[-1], f'"{" ".join(start)}" opens {len(found)} replies') for start, found in opened.items() if len(found) > most]
    shaped = [n for n, reply in jokes if CONTRAST.search(reply)]
    if len(shaped) > .03 * len(jokes):
        out.append((shaped[-1], f'{len(shaped)} of {len(jokes)} replies use "not X, that\'s Y": {shaped}'))
    return sorted(out)


def main():
    pilot = [json.loads(line) for line in PILOT.read_text(encoding='utf-8').splitlines()] if PILOT.exists() else []
    rows = pilot + [row for path in sorted(SOURCE.glob('*.txt')) for row in parse(path.read_text(encoding='utf-8'), path.name)]
    problems = check(rows, reserved())
    rows = [dict(row, id=n) for n, row in enumerate(rows, 1)]
    (SOURCE / 'humor_set.jsonl').write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')
    for n, problem in problems:
        print(f"{n + 1}: {problem}\n    {rows[n]['he']} => {rows[n].get('reply', rows[n].get('tool'))}")
    jokes = [row for row in rows if row['style'] in HUMOR]
    print(len(rows), 'records', dict(collections.Counter(row['style'] for row in rows)))
    print('heat of the jokes', dict(sorted(collections.Counter(row['heat'] for row in jokes).items())), len(problems), 'problems')
    sys.exit(bool(problems))


if __name__ == '__main__':
    main()
