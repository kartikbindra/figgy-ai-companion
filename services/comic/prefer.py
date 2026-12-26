"""Teach the comedian to prefer the chosen replies over its own worst drafts (DPO) on two Kaggle T4s.

Each pair holds one line and two replies to it. Pairs from one tenth of the lines are kept out to measure progress. After every
epoch the model answers lines it never trained on, so the versions can be compared by hand.
"""
import argparse
import json
import math
from pathlib import Path
import random
import time

import torch
import torch.distributed as dist
from torch.nn.functional import cross_entropy, logsigmoid

from . import qwen
from .drafts import lines, prompt, worst
from .tool_rows import rows as tool_requests
from .tune import OPENERS, Tuner, chat, pack, tool_example

# ANCHOR also teaches the good reply directly. Most were written for Figgy, so avoiding the bad one is not enough.
BETA, ANCHOR = .1, .5


def preference_loss(chosen, rejected, chosen_before, rejected_before):
    """Low when training widened the gap between the good and bad reply."""
    return -logsigmoid(BETA * ((chosen - rejected) - (chosen_before - rejected_before)))


def split(pairs):
    """Hold out whole lines, never one reply of a line that is also trained on."""
    ids = sorted({p['id'] for p in pairs})
    held = set(random.Random(3).sample(ids, max(1, len(ids) // 10)))
    return [p for p in pairs if p['id'] not in held], [p for p in pairs if p['id'] in held]


def likelihood(tuner, rows):
    """Log probability of each reply, summed over its tokens."""
    ids, attend, learn = tuner.tensors(rows)
    with torch.autocast('cuda', torch.float16):
        hidden = tuner.core.model(input_ids=ids, attention_mask=attend, use_cache=False).last_hidden_state
        mask = learn[:, 1:]
        logits = tuner.core.lm_head(hidden[:, :-1][mask])
    each = -cross_entropy(logits.float(), ids[:, 1:][mask], reduction='none')
    where = torch.arange(len(rows), device=tuner.device)[:, None].expand_as(mask)[mask]
    return torch.zeros(len(rows), device=tuner.device).index_add(0, where, each)


def batches(pairs, budget, seed):
    # A pair costs both of its replies, padded to the longer one.
    return pack([(range(2 * max(len(good[0]), len(bad[0]))),) for good, bad in pairs], budget, seed)


@torch.no_grad()
def measure(tuner, pairs):
    """Log probabilities for every pair, as a (pairs, 2) tensor on every GPU."""
    out = torch.zeros(len(pairs), 2, device=tuner.device)
    for batch in batches(pairs, 6000, 0)[tuner.rank::tuner.world]:
        found = likelihood(tuner, [pairs[i][0] for i in batch] + [pairs[i][1] for i in batch])
        out[torch.tensor(batch, device=tuner.device)] = found.view(2, -1).T
    dist.all_reduce(out)
    return out


def own_drafts(tuner, pairs, rounds=3):
    """Swap in this model's own replies as the bad ones. It learns little from avoiding what it would never say."""
    rows = list({p['id']: p for p in pairs if not p.get('rated')}.values())
    replies = [[] for _ in rows]
    for _ in range(rounds):
        for found, reply in zip(replies, tuner.write([prompt(r) for r in rows])):
            found.append(reply)
    tuner.dump('drafts.json', [dict(r, replies=found) for r, found in zip(rows, replies)])
    return [p for p in pairs if p.get('rated')] + [dict(r, bad=bad) for r, found in zip(rows, replies) for bad in worst(r['he'], r['good'], found)]


def fit(tuner, pairs, anchors, before, rate, epochs, after_epoch):
    plans = [batches(pairs, 4500, epoch) for epoch in range(epochs)]
    plans = [plan[:len(plan) // tuner.world * tuner.world] for plan in plans]
    total, step, began = sum(map(len, plans)) // tuner.world, 0, time.monotonic()
    optimizer = torch.optim.AdamW(tuner.params, lr=rate, weight_decay=0.)
    scaler = torch.amp.GradScaler('cuda', init_scale=1024.)
    for epoch, plan in enumerate(plans):
        tuner.model.train()
        tuner.checkpointing(True)
        recent = []
        for at in range(0, len(plan), tuner.world):
            for group in optimizer.param_groups:
                group['lr'] = rate * min(1., (step + 1) / 10) * (.1 + .9 * .5 * (1 + math.cos(math.pi * step / total)))
            batch = plan[at + tuner.rank]
            found = likelihood(tuner, [pairs[i][0] for i in batch] + [pairs[i][1] for i in batch]).view(2, -1)
            old = before[torch.tensor(batch, device=tuner.device)].T
            tokens = torch.tensor([len(pairs[i][0][0]) - pairs[i][0][1] for i in batch], device=tuner.device)
            anchor = torch.tensor([anchors[i] for i in batch], device=tuner.device)
            value = (preference_loss(found[0], found[1], old[0], old[1]) - anchor * found[0] / tokens).sum()
            wider = ((found[0] - found[1]) > (old[0] - old[1])).sum()
            stats = torch.tensor([value.item(), wider.item(), len(batch)], device=tuner.device, dtype=torch.float64)
            dist.all_reduce(stats)
            tuner.step(value / stats[2].item(), optimizer, scaler)
            recent.append((stats / stats[2]).tolist())
            step += 1
            if step % 25 == 0:
                last = recent[-25:]
                tuner.say(f'step {step}/{total} loss {sum(r[0] for r in last) / len(last):.3f} gap wider {sum(r[1] for r in last) / len(last):.0%} '
                          f'peak {torch.cuda.max_memory_allocated() / 2**30:.1f} GB, {(time.monotonic() - began) / step * (total - step) / 60:.0f} min left')
        tuner.model.eval()
        tuner.checkpointing(False)
        after_epoch(epoch + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pairs', type=Path, required=True)
    parser.add_argument('--checks', type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rate', type=float, default=1e-4)
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--own', action='store_true', help='Write fresh bad replies with this model first')
    parser.add_argument('--trial', action='store_true', help='A few pairs and one pass, to check speed and memory')
    args = parser.parse_args()
    dist.init_process_group('nccl')
    tuner = Tuner(args)
    pairs = json.loads(args.pairs.read_text(encoding='utf-8'))
    if args.trial:
        pairs, args.epochs = random.Random(1).sample(pairs, min(60, len(pairs))), 1
    if args.own:
        tuner.model.eval()
        torch.manual_seed(21 + tuner.rank)
        with tuner.model.disable_adapter():
            pairs = own_drafts(tuner, pairs)
    train, held = split(pairs)
    encode = lambda rows: list(zip(tuner.encode([(prompt(r), r['good']) for r in rows]), tuner.encode([(prompt(r), r['bad']) for r in rows])))
    ready, apart = encode(train), encode(held)
    # Of two rated replies, the better one may still be weak: learn the direction, not the reply.
    anchors = [0. if p.get('rated') else ANCHOR for p in train]
    # Requests must keep reaching their tool, so a joke is the wrong answer to them.
    pick = random.Random(5)
    calls = [tool_example(*row) for row in pick.sample(tool_requests(), 48)]
    ready += list(zip(tuner.encode(calls), tuner.encode([(p, pick.choice(train)['good']) for p, _ in calls])))
    anchors += [ANCHOR] * len(calls)
    tuner.say(f'{len(ready)} pairs to learn, {len(apart)} held out, {sum(len(a[0]) + len(b[0]) for a, b in ready):,} tokens an epoch')
    checks = json.loads(args.checks.read_text(encoding='utf-8'))
    requests = [chat(qwen.persona('normal') + qwen.TOOL_RULES, [], text, True) for text in checks]
    tests = [{'history': [], 'he': he} for he in OPENERS] + [{'history': r['history'], 'he': r['he']} for r in lines() if r['kind'] == 'test']
    # Tested in the layout the app really sends.
    tests = [dict(t, mode=mode, live=qwen.intent(t['he']) != 'request') for t in tests for mode in qwen.MODES for _ in range(2)]
    tuner.model.eval()
    with tuner.model.disable_adapter():
        before, apart_before = measure(tuner, ready), measure(tuner, apart)
    versions, report = [], []

    def after_epoch(epoch):
        found = measure(tuner, apart)
        gap, old = found[:, 0] - found[:, 1], apart_before[:, 0] - apart_before[:, 1]
        report.append({'epoch': epoch, 'held out: prefers the good reply': (gap > 0).float().mean().item(),
                       'held out: gap wider than before': (gap > old).float().mean().item(),
                       'good reply log probability change': (found[:, 0] - apart_before[:, 0]).mean().item(),
                       'bad reply log probability change': (found[:, 1] - apart_before[:, 1]).mean().item()})
        tuner.say(json.dumps(report[-1]))
        if epoch:
            tuner.save('adapter' if epoch == args.epochs else f'adapter-epoch-{epoch}')
        torch.manual_seed(31 + tuner.rank)
        replies = tuner.write([prompt(t) for t in tests])
        versions.append({'epoch': epoch, 'replies': [dict(t, reply=r) for t, r in zip(tests, replies)],
                         'tools': dict(zip(checks, tuner.write(requests, greedy=True)))})
        tuner.dump('versions.json', versions)
        tuner.dump('report.json', report)
        tuner.say(f'epoch {epoch} answered the test lines')

    after_epoch(0)
    fit(tuner, ready, anchors, before, args.rate, args.epochs, after_epoch)
    dist.destroy_process_group()


if __name__ == '__main__':
    main()
