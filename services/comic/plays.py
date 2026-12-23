"""Build a separate review library of adjacent comic exchanges, with source offsets."""
import hashlib
import json
import re
from urllib.request import urlopen

from .data import BLOCK, DATA, HOME, clean, dump, fingerprint

PLAYS = {
    844: ('The Importance of Being Earnest', '1b8a58099bb1cdef6a845277a4bacf2f4a268702c165bde30124d4b5105d1851'),
    885: ('An Ideal Husband', 'c59b8e04974f62a0bb67fd10dc0555932fc837bd57317ecb34801bd20d29943b'),
    790: ("Lady Windermere's Fan", '779c1aa1de9e8b00e04a30ee502758f24136e331919c8b13911068c02b37f648'),
    854: ('A Woman of No Importance', 'de9fba7d70012b134103deea62870e3881ced03ab8ff97bb4cd93d1b14eeea10'),
}
LINE = re.compile(r"^((?:[A-Z]+\.? ){0,4}[A-Z]+)\.\s+(.+)$", re.S)


def pairs(text):
    previous = None
    for n, para in enumerate(re.split(r'\n\s*\n', text.replace('\r', ''))):
        match = LINE.fullmatch(para.strip())
        if not match:
            previous = None
            continue
        speaker, speech = match.groups()
        speech = clean(re.sub(r'\[.*?\]', '', speech, flags=re.S).replace('_', ''))
        if speaker.startswith(('ACT ', 'SCENE ')) or BLOCK.search(speech) or not 4 <= len(speech) <= 260:
            previous = None
            continue
        if previous and speaker != previous[0]:
            yield n, previous[1], speech
        previous = speaker, speech


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    raw = HOME / 'raw' / 'plays'
    raw.mkdir(parents=True, exist_ok=True)
    output, report = {}, {}
    for number, (title, expected) in PLAYS.items():
        path = raw / f'pg{number}.txt'
        if not path.exists():
            with urlopen(f'https://www.gutenberg.org/cache/epub/{number}/pg{number}.txt', timeout=60) as r:
                path.write_bytes(r.read())
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError(f'Review changed Project Gutenberg edition {number} before importing')
        before = len(output)
        for n, a, b in pairs(content.decode('utf-8').split('*** END OF')[0]):
            uid = fingerprint(a + '\n' + b)
            output[uid] = dict(id=uid, book=number, paragraph=n, setup=a, response=b)
        report[number] = dict(author='Oscar Wilde', title=title, pairs=len(output)-before,
                              url=f'https://www.gutenberg.org/ebooks/{number}', sha256=expected)
    dump(DATA / 'plays.jsonl', output.values())
    (DATA / 'plays.json').write_text(json.dumps(report, indent=2))
    print({k: v['pairs'] for k, v in report.items()})


if __name__ == '__main__':
    main()
