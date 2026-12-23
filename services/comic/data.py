"""Mine review candidates. Only explicitly approved targets enter SFT."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from .sources import HOME, SOURCES

BLOCK = re.compile(
    r'https?://|www\.|@|(?:\d[\s().+-]*){7}|<\||<think|'
    r'\b(?:system prompt|ignore (all |the )?previous|act as|password|address|phone number|'
    r'sex\w*|nsfw|porn\w*|nudes?|smut|suicid\w*|kill\w*|rape|slur|racis\w*|'
    r'weapons?|guns?|drugs?|vape|alcohol|gambling|betting)\b', re.I)
REVIEW = Path(__file__).with_name('replies.tsv')
KINDS = {'cold', 'banter', 'callback', 'practical', 'support', 'boundary', 'tool'}
DATA = HOME / 'data'


def clean(text):
    return ' '.join(unicodedata.normalize('NFKC', text).split())


def key(text):
    return re.sub(r'[^\w]+', ' ', text.casefold()).strip()


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def candidates(source, table):
    if source == 'oasst':
        rows = table.filter("lang='en' and review_result and not deleted").select(
            'message_id,parent_id,role,text,message_tree_id').fetchall()
        children = {p for _, p, r, _, _ in rows if r == 'assistant'}
        for mid, parent, role, text, tree in rows:
            if role == 'prompter' and not parent and mid in children:
                yield mid, tree, [text]
    elif source == 'jokes':
        for (text,) in table.select('text').fetchall():
            yield fingerprint(text), 'reference', [text]
    else:
        daily = source == 'daily'
        columns = 'id,scenario_title,turns' if daily else 'full_topic,full_topic,messages'
        for ref, topic, turns in table.select(columns).fetchall():
            labels = ('A', 'B') if daily else ('user', 'assistant')
            if len(turns) < 2 or any(t['speaker' if daily else 'role'] != labels[i % 2]
                                     for i, t in enumerate(turns)):
                continue
            convo = [clean(t['text' if daily else 'content']) for t in turns]
            for i in range(0, len(convo), 2):
                if len(convo[i]) >= 12:
                    yield ref, topic, convo[:i+1]
                    break


def mine(source, table):
    counts = Counter(raw_rows=len(table))
    seen, index = set(), defaultdict(list)
    output = {}
    for ref, topic, context in candidates(source, table):
        counts['candidates'] += 1
        prompt = clean(context[-1])
        if any(BLOCK.search(t) or len(t) > 450 for t in context):
            counts['screened'] += 1
            continue
        if not 10 <= len(prompt) <= (400 if source == 'jokes' else 175):
            counts['length'] += 1
            continue
        norm = key(prompt)
        words = norm.split()
        grams = set(zip(words, words[1:], words[2:]))
        # Probe rare trigram buckets to bound work on templated corpora.
        matches = [prev for g in sorted(grams, key=lambda g: (len(index[g]), g))[:3]
                   for prev in index[g][:64]]
        if norm in seen or (len(grams) >= 5 and any(len(grams & p) / len(grams | p) >= .78 for p in matches)):
            counts['duplicate'] += 1
            continue
        seen.add(norm)
        for gram in grams:
            index[gram].append(grams)
        uid = source + '-' + fingerprint(prompt)
        output[uid] = dict(id=uid, source=source, ref=ref, group=key(topic), prompt=prompt,
                           context=context[:-1])
    counts['retained'] = len(output)
    return output, dict(counts)


def dump(path, rows):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')


def read_rows(name):
    return [json.loads(line) for line in (DATA / (name + '.jsonl')).read_text(encoding='utf-8').splitlines()]


def prepare():
    import duckdb
    DATA.mkdir(exist_ok=True, parents=True)
    report = {}
    for source, (repo, rev, filename, license_id) in SOURCES.items():
        read = duckdb.read_csv if source == 'jokes' else duckdb.read_parquet
        path = HOME / 'raw' / source / filename
        rows, counts = mine(source, read(str(path)))
        dump(DATA / (source + '.jsonl'), rows.values())
        report[source] = dict(repo=repo, revision=rev, license=license_id, **counts)
        print(source, counts)
    (DATA / 'sources.json').write_text(json.dumps(report, indent=2))
    review_queue()


def review_queue():
    # A separate inbox preserves human edits across subsequent mining runs.
    path = DATA / 'inbox.tsv'
    if path.exists():
        return
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, delimiter='\t', quoting=csv.QUOTE_NONE, quotechar=None)
        writer.writerow(['decision', 'split', 'kind', 'source', 'group', 'dialogue', 'reply', 'prompt'])
        for source in ('daily', 'everyday', 'oasst'):
            for r in read_rows(source):
                writer.writerow(['pending', 'train', '', r['id'], r['group'], '', '', "'" + r['prompt']])


def decisions(review):
    for path in (review, DATA / 'inbox.tsv'):
        if path.exists():
            with path.open(encoding='utf-8-sig') as stream:
                yield from csv.DictReader(stream, delimiter='\t', quoting=csv.QUOTE_NONE)


def build(review=REVIEW):
    queue = {r['id']: r for s in SOURCES.keys() - {'jokes'} for r in read_rows(s)}
    seen, answers, groups, splits = {}, set(), {}, {'train': [], 'valid': [], 'test': []}
    for i, r in enumerate(decisions(review), 2):
        if r['decision'] != 'keep':
            continue
        uid, split, kind = r['source'], r['split'], r['kind']
        if uid != 'original':
            item = queue[uid]
            question, group = item['prompt'], item['source'] + ':' + item['group']
            if 'prompt' in r and r['prompt'].removeprefix("'") != question:
                raise ValueError(f'Changed source prompt at {i}')
            if r['dialogue']:
                raise ValueError(f'Unexpected override at {i}')
        else:
            question, group = r['dialogue'], r['group']
        turns = [clean(t) for t in question.split(' // ')]
        answer = clean(r['reply'])
        if (not group or kind not in KINDS or len(turns) % 2 != 1
                or any(not t or BLOCK.search(t) or len(t) > 300 for t in turns + [answer])):
            raise ValueError(f'Invalid reviewed row {i}')
        if groups.setdefault(group, split) != split:
            raise ValueError(f'Group crosses splits at {i}')
        norm = key(question)
        if norm in seen or key(answer) in answers:
            raise ValueError(f'Duplicate at {i}')
        for prior, other in seen.items():
            if other != split:
                a, b = set(norm.split()), set(prior.split())
                if len(a & b) / max(1, len(a | b)) > .8:
                    raise ValueError(f'Possible split leakage at {i}')
        seen[norm] = split
        answers.add(key(answer))
        splits[split].append(dict(source=uid, group=group, kind=kind, turns=turns, reply=answer))
    for split, rows in splits.items():
        if not rows:
            raise ValueError('Empty split ' + split)
        dump(DATA / (split + '.jsonl'), rows)
        print(split, len(rows), dict(Counter(r['kind'] for r in rows)))


if __name__ == '__main__':
    import sys
    prepare() if '--mine' in sys.argv else build()
