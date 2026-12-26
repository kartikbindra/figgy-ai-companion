"""Teach the model to prefer the good reply in each pair over the bad one (DPO), on an Apple GPU with 16 GB.

    python -m services.mean.training.train NAME [--pairs FILE] [--start ADAPTER] [--epochs 3]

Each pair is {"id": 1, "he": "...", "good": "...", "bad": "..."}. See the training section of ../README.md.
"""
import argparse
import json
import math
from pathlib import Path
import random
import time

from .. import HOME
from ..prompt import SYSTEM, TOOL_RULES
from .layout import chat
from .tool_requests import rows as tool_requests

MODEL = HOME / 'models' / 'mlx-4bit'
TARGETS = {f'self_attn.{n}_proj' for n in 'qkvo'} | {f'mlp.{n}_proj' for n in ('gate', 'up', 'down')}
RANK, ALPHA = 16, 16
BETA, ANCHOR = .1, .5


def split(pairs):
    """Hold out one message in ten, to notice memorising."""
    ids = sorted({p['id'] for p in pairs})
    held = set(random.Random(3).sample(ids, max(1, len(ids) // 10)))
    return [p for p in pairs if p['id'] not in held], [p for p in pairs if p['id'] in held]


def weights(gap, gap_before, tokens):
    """How far to push the good and the bad reply: the gradient of the loss with respect to each log probability."""
    pull = BETA / (1 + math.exp(BETA * (gap - gap_before)))
    return -(pull + ANCHOR / tokens), pull


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('name')
    parser.add_argument('--pairs', type=Path, default=Path(__file__).with_name('pairs.json'))
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--rate', type=float, default=5e-5)
    parser.add_argument('--group', type=int, default=4, help='Pairs per weight update')
    parser.add_argument('--tools', type=int, default=24, help='Tool requests mixed in')
    parser.add_argument('--start', type=Path, help='Carry on from this saved adapter folder instead of the original model')
    parser.add_argument('--limit', type=int, help='Use only this many training pairs, for a test')
    parser.add_argument('--minutes', type=float, default=240, help='Stop and save after this long')
    args = parser.parse_args()
    folder = HOME / 'adapters' / args.name
    if folder.exists():
        parser.error(f'{folder} already exists. Pick another name.')

    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten, tree_map
    from mlx_lm import load
    from mlx_lm.tuner.trainer import grad_checkpoint
    from mlx_lm.tuner.utils import linear_to_lora_layers

    mx.random.seed(7)
    mx.set_memory_limit(int(9 * 2**30))
    mx.set_cache_limit(2**29)  # otherwise freed memory piles up and macOS starts swapping
    model, tokenizer = load(str(MODEL))
    model.freeze()
    lora = {'rank': RANK, 'scale': ALPHA / RANK, 'dropout': 0., 'keys': sorted(TARGETS)}
    linear_to_lora_layers(model, len(model.layers), lora)
    if args.start:
        model.load_weights(str(args.start / 'adapters.safetensors'), strict=False)
    system = SYSTEM + TOOL_RULES

    def encode(he, reply):
        start = tokenizer.encode(chat(system, [], he, True), add_special_tokens=False)
        return mx.array(start + tokenizer.encode(reply + '<|im_end|>', add_special_tokens=False)), len(start)

    train, held = split(json.loads(args.pairs.read_text(encoding='utf-8')))
    pick = random.Random(5)
    train = train[:args.limit]
    ready = [(encode(p['he'], p['good']), encode(p['he'], p['bad'])) for p in train]
    # A joke is the wrong answer to a request for a tool.
    for request, name, arguments in pick.sample(tool_requests(), args.tools):
        call = '<tool_call>\n{"name": "%s", "arguments": %s}\n</tool_call>' % (name, json.dumps(arguments, ensure_ascii=False))
        ready.append((encode(request, call), encode(request, pick.choice(train)['good'])))
    apart = [(encode(p['he'], p['good']), encode(p['he'], p['bad'])) for p in held]

    def likelihood(tokens, start):
        logits = model.lm_head(model.model(tokens[None, :-1])[:, start - 1:]).astype(mx.float32)
        return -nn.losses.cross_entropy(logits, tokens[None, start:]).sum()

    def measure(pairs):
        out = []
        for good, bad in pairs:
            values = likelihood(*good), likelihood(*bad)
            mx.eval(values)
            out.append((values[0].item(), values[1].item()))
        return out

    began = time.monotonic()
    model.eval()
    before, apart_before = measure(ready), measure(apart)  # the model as it starts: the original, or --start
    print(f'{len(ready)} pairs, {len(apart)} held out, first scores took {time.monotonic() - began:.0f}s, peak {mx.get_peak_memory() / 2**30:.1f} GB', flush=True)
    grad_checkpoint(model.layers[0])
    grad_fn, optimizer = nn.value_and_grad(model, likelihood), optim.AdamW(learning_rate=args.rate, weight_decay=0.)
    folder.mkdir(parents=True)
    log, report, step, began = [], [], 0, time.monotonic()
    total = args.epochs * math.ceil(len(ready) / args.group)

    def save(name):
        path = folder / name
        path.mkdir(exist_ok=True)
        mx.save_safetensors(str(path / 'adapters.safetensors'), dict(tree_flatten(model.trainable_parameters())))
        (path / 'adapter_config.json').write_text(json.dumps({'fine_tune_type': 'lora', 'num_layers': len(model.layers),
                                                              'lora_parameters': lora, 'model': str(MODEL)}, indent=1))
        (folder / 'log.json').write_text(json.dumps({'steps': log, 'held_out': report}, indent=1))

    late = False
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = random.Random(epoch).sample(range(len(ready)), len(ready))
        for at in range(0, len(order), args.group):
            group, started, grads, wider = order[at:at + args.group], time.monotonic(), None, 0
            for i in group:
                (good, bad), (good_before, bad_before) = ready[i], before[i]
                good_now, good_grad = grad_fn(*good)
                mx.eval(good_now, good_grad)
                bad_now, bad_grad = grad_fn(*bad)
                mx.eval(bad_now, bad_grad)
                gap, old = good_now.item() - bad_now.item(), good_before - bad_before
                up, down = weights(gap, old, len(good[0]) - good[1])
                part = tree_map(lambda g, b: (up * g + down * b) / len(group), good_grad, bad_grad)
                grads = part if grads is None else tree_map(mx.add, grads, part)
                mx.eval(grads)
                wider += gap > old
            step += 1
            optimizer.learning_rate = args.rate * min(1., step / 5) * (.1 + .9 * .5 * (1 + math.cos(math.pi * step / total)))
            grads, norm = optim.clip_grad_norm(grads, 1.)
            optimizer.update(model, grads)
            mx.eval(model.trainable_parameters(), optimizer.state, norm)
            log.append({'step': step, 'of': total, 'gap_wider': f'{wider}/{len(group)}', 'grad': round(norm.item(), 2),
                        'seconds': round(time.monotonic() - started, 1), 'peak_gb': round(mx.get_peak_memory() / 2**30, 1),
                        'cache_gb': round(mx.get_cache_memory() / 2**30, 1)})
            print(log[-1], flush=True)
            late = time.monotonic() - began > args.minutes * 60
            if late:
                print('Time limit reached.', flush=True)
                break
        model.eval()
        now = measure(apart)
        report.append({'epoch': epoch,
                       'prefers_good': sum(g > b for g, b in now) / len(now),
                       'prefers_good_before': sum(g > b for g, b in apart_before) / len(now),
                       'good_change': sum(n[0] - o[0] for n, o in zip(now, apart_before)) / len(now),
                       'bad_change': sum(n[1] - o[1] for n, o in zip(now, apart_before)) / len(now)})
        print(report[-1], flush=True)
        save(f'epoch-{epoch}')
        if late:
            break
    print('Saved', folder, flush=True)


if __name__ == '__main__':
    main()
