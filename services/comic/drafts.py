"""Have the untouched model answer each line in lines.txt several times on Kaggle, so its best and worst can be marked."""
import argparse
import json
from pathlib import Path
import re

from . import qwen

LINES = Path(__file__).with_name('lines.txt')
# Three replies at the app's own temperature and three looser ones, so the choices differ from each other.
HEATS = [qwen.TEMPERATURE] * 3 + [1.1] * 3


def lines(path=LINES):
    """Return {id, kind, history, he, mode, live}. `live` rows use the app's real layout with the tool list."""
    out, kind = [], None
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.startswith('['):
            kind = line.strip('[]')
        elif line.strip() and not line.startswith('#'):
            *history, he = [turn.strip() for turn in line.split(' // ')]
            n = len(out)
            out.append({'id': n, 'kind': kind, 'history': history, 'he': he, 'mode': 'trash talk' if n % 3 == 2 else 'normal',
                        'live': n % 2 == 0 and qwen.intent(he) != 'request'})
    return out


def prompt(row):
    from .tune import chat
    return chat(qwen.persona(row['mode']) + (qwen.TOOL_RULES if row['live'] else ''), row['history'], row['he'], row['live'])


CHOICES = Path(__file__).with_name('choices.txt')
# Figgy's habits to train away, worst first: stock openings, invented history, then stock endings.
FAULTS = [re.compile(p, re.I) for p in (
    r"\byou(?:'|\u2019)?re (?:not )?(?:just )?(?:like )?the (?:first|second|third|fifth|kind|only|type|last)",
    r"(?:first|second|third|same|last) (?:time|thing|one)|last (?:week|month|year|time)|remember|you said|your (?:dad|father|mom|mum|ex)|again\b|still have ?n.t|since (?:19|20)",
    r"what(?:'|\u2019)?s next|how(?:'|\u2019)?s that|i(?:'|\u2019)?ve seen|broken|funeral|what(?:'|\u2019)?s the (?:point|catch)")]


def plain(text):
    return ' '.join(text.replace('\u2019', "'").split())


def worst(he, good, replies, spare=(), bad=2):
    """The most tiresome replies, by Figgy's known habits. `spare` numbers are fine and are never returned."""
    ranked, used, out = [], set(), []
    for n, reply in enumerate(replies):
        if n not in spare and plain(reply) != plain(good):
            weight = sum((3 - i) * bool(fault.search(reply)) for i, fault in enumerate(FAULTS))
            ranked.append((-weight - (he[:-1].lower() in reply.lower()), n, reply))
    for _, _, reply in sorted(ranked):
        if len(out) < bad and plain(reply) and plain(reply)[:30] not in used:
            used.add(plain(reply)[:30])
            out.append(reply)
    return out


def pairs(drafts, path=CHOICES, bad=2):
    """Join the chosen replies with Figgy's own worst drafts. Return one row per (good, bad) pair."""
    spoken, out = {row['id']: row for row in lines()}, []
    drafts = {row['id']: row for row in drafts}
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        number, text, fine = re.fullmatch(r'(\d+) (.*?)(?: \[([\d ]+)\])?', line).groups()
        row = drafts[int(number)]
        if row['he'] != spoken[row['id']]['he']:
            raise ValueError(f'Draft {number} answers a different line. Write the drafts again.')
        spare = {int(n) for n in (fine or '').split()}
        if text.startswith('='):
            spare.add(int(text[1:]))
            text = row['replies'][int(text[1:])]
        good = plain(text)
        out += [{**{k: row[k] for k in ('id', 'kind', 'history', 'he', 'mode', 'live')}, 'good': good, 'bad': reply}
                for reply in worst(row['he'], good, row['replies'], spare, bad)]
    return out


def main():
    import torch
    import torch.distributed as dist
    from .tune import Tuner
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    dist.init_process_group('nccl')
    tuner = Tuner(args)
    tuner.model.eval()
    torch.manual_seed(21 + tuner.rank)
    rows = [row for row in lines() if row['kind'] != 'test']
    replies = [[] for _ in rows]
    with tuner.model.disable_adapter():
        for n, heat in enumerate(HEATS):
            for found, reply in zip(replies, tuner.write([prompt(row) for row in rows], heat=heat)):
                found.append(reply)
            tuner.dump('drafts.json', [dict(row, replies=found) for row, found in zip(rows, replies)])
            tuner.say(f'round {n + 1} of {len(HEATS)}: {len(rows)} replies, for example', json.dumps(replies[n][-1]))
    dist.destroy_process_group()


if __name__ == '__main__':
    main()
