"""Train the 8B on the written humor set on two Kaggle T4s, and answer the same unseen lines before and after.

    torchrun --nproc_per_node=2 -m services.comic.humor_train --rows humor_set.jsonl --checks checks.json --push push.json --base DIR --output DIR

On one GPU, as on Colab, use --nproc_per_node=1 and add --share 2 --resume. It then learns the same and can be stopped and continued.

Every prompt comes from qwen.build, so the model learns in the layout the app really sends. They all open with the same long
instructions and tool list, so many records are trained behind one copy of it.
"""
import argparse
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import random
import re

from . import qwen, tool_rows

LINES = Path(__file__).with_name('trial_lines.txt')
HELD_BACK = 20  # One record in this many is kept out, to see when training starts to memorise.
BUDGET = 1500  # Tokens in one batch, not counting the shared opening.
REPEATS = 2  # The trial lost tool requests, so every tool example is shown this often in each pass.
STRONG = re.compile(r'fuck|shit|bastard', re.I)
# The app always asks for swearing. A clean joke is trained without that request, or it would teach him to ignore it.
SWEAR = ', with strong swearing such as "fucking" or "shit" worked into the joke, not added at the end'


class Runtime:
    """The parts of the local model that qwen.build asks about."""
    companion_context = 6144

    def count_tokens(self, messages):
        return 0


def prompt(row, note=None):
    from .tune import render
    said = [*row['history']]
    turns = [{'status': 'complete', 'request': {'prompt': he}, 'outputs': {'reply': figgy}} for he, figgy in zip(said[::2], said[1::2])]
    messages, _ = qwen.build(Runtime(), row['he'], turns, (), tools=True, refer=False, note=note, chosen='roast')
    return render([{'role': m.role, 'content': m.content} for m in messages], qwen.TOOLS)


def note(he):
    """The note the app adds to a message."""
    return qwen.mood(he, tools=True)


def examples(row):
    """Return (prompt, reply) pairs for one record."""
    asked = prompt(row, note(row['he']))
    if row['style'] == 'tool':
        call = json.dumps({'name': row['tool'], 'arguments': row['arguments']}, ensure_ascii=False)
        return [(asked, f'<tool_call>\n{call}\n</tool_call>')] * REPEATS
    return [(asked if STRONG.search(row['reply']) else asked.replace(SWEAR, ''), row['reply'])]


def chosen(rows):
    """Leave out the kind replies to sad messages, which he no longer wants, and add the older written tool requests."""
    more = [{'id': f'tool-{n}', 'style': 'tool', 'history': [], 'he': he, 'tool': name, 'arguments': arguments}
            for n, (he, name, arguments) in enumerate(tool_rows.rows())]
    return [row for row in rows if row['style'] != 'serious'] + more


def split(rows):
    """Hold back the same share of every style."""
    kinds, held = {}, set()
    for row in rows:
        kinds.setdefault(row['style'], []).append(row['id'])
    for style, ids in kinds.items():
        held |= set(random.Random(style).sample(ids, len(ids) // HELD_BACK))
    return [r for r in rows if r['id'] not in held], [r for r in rows if r['id'] in held]


def lines(path=LINES):
    """Return the unseen test messages as {kind, history, he}."""
    out, kind = [], None
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.startswith('['):
            kind = line.strip('[]')
        elif line.strip() and not line.startswith('#'):
            *history, he = [turn.strip() for turn in line.split(' // ')]
            out.append({'kind': kind, 'history': history, 'he': he})
    return out


def shared(rows):
    """How many opening tokens all of these rows have in common, never counting a reply."""
    first, last = min(r[0] for r in rows), max(r[0] for r in rows)
    same = next((i for i, (a, b) in enumerate(zip(first, last)) if a != b), min(len(first), len(last)))
    return min(same, *(start - 1 for _, start in rows))


def together(rows, opening):
    """Lay rows out behind one copy of their opening. Return (ids, positions, what each token may see, graded tokens).

    Each row sees the opening and itself, at the positions it would have alone, so the loss is the same as one row at a time."""
    import torch
    ids, places, owner, graded = list(rows[0][0][:opening]), list(range(opening)), [0] * opening, [False] * opening
    for n, (row, start) in enumerate(rows, 1):
        ids += row[opening:]
        places += range(opening, len(row))
        owner += [n] * (len(row) - opening)
        graded += [at >= start for at in range(opening, len(row))]
    owner = torch.tensor(owner)
    sees = ((owner[:, None] == owner[None]) | (owner[None] == 0)).tril()
    return torch.tensor([ids]), torch.tensor([places]), sees[None, None], torch.tensor(graded)


def packed_loss(core, rows, opening, device):
    """Return summed loss over reply tokens and their count."""
    import torch
    ids, places, sees, graded = (t.to(device) for t in together(rows, opening))
    hidden = core.model(input_ids=ids, position_ids=places, attention_mask=sees, use_cache=False).last_hidden_state[0]
    # The first token after the opening belongs to the prompt, so a graded token always follows one of its own row.
    at = graded.nonzero()[:, 0]
    logits = core.lm_head(hidden[at - 1])
    return torch.nn.functional.cross_entropy(logits.float(), ids[0, at], reduction='sum'), len(at)


def tuner_class():
    """The trainer from tune.py, with many rows behind one opening."""
    import torch
    from .tune import Tuner

    class Packed(Tuner):
        opening = 0

        def group(self, rows, budget, seed):
            order = random.Random(str(seed)).sample(range(len(rows)), len(rows))
            batches, used = [[]], 0
            for i in order:
                size = len(rows[i][0]) - self.opening
                if batches[-1] and used + size > budget:
                    batches.append([])
                    used = 0
                batches[-1].append(i)
                used += size
            return batches

        def loss(self, rows):
            with torch.autocast('cuda', torch.float16):
                return packed_loss(self.core, rows, self.opening, self.device)

        def same(self, rows):
            """Stop at once if sharing the opening does not give the loss of the ordinary layout."""
            with torch.no_grad():
                (one, n), (many, m) = Tuner.loss(self, rows), self.loss(rows)
            self.say(f'loss one at a time {one.item() / n:.4f}, behind one opening {many.item() / m:.4f}')
            if n != m or abs(one.item() - many.item()) > .02 * one.item():
                raise ValueError('Sharing the opening changes the loss.')

        def fits(self, rows, budget):
            """Try the largest batch before the long tests, so running out of memory shows up in the first minutes."""
            batch = max(self.group(rows, budget, 'humor0'), key=lambda b: sum(len(rows[i][0]) - self.opening for i in b))
            value, count = self.loss([rows[i] for i in batch])
            (value / count).backward()
            for p in self.params:
                p.grad = None
            self.say(f'the largest batch fits, peak {torch.cuda.max_memory_allocated() / 2**30:.1f} GB')

    return Packed


@contextmanager
def steered(core, push):
    """Add the kept steering push to one layer's output while replies are written."""
    import torch
    layer = core.model.layers[push['layer']]
    vector = torch.tensor(push['vector']) * push['strength']

    def add(module, given, out):
        hidden = out[0] if isinstance(out, tuple) else out
        hidden = hidden + vector.to(hidden)
        return (hidden, *out[1:]) if isinstance(out, tuple) else hidden

    hook = layer.register_forward_hook(add)
    try:
        yield
    finally:
        hook.remove()


def finished(path):
    """Return one version's saved answers, or None when they are missing or cut off."""
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def main():
    import torch
    from .tune import Progress
    import torch.distributed as dist
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--rows', type=Path, required=True)
    parser.add_argument('--checks', type=Path, required=True)
    parser.add_argument('--push', type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--rate', type=float, default=1e-4)
    parser.add_argument('--epochs', type=int, default=3)
    parser.add_argument('--samples', type=int, default=2)
    parser.add_argument('--share', type=int, default=1, help='batches each GPU takes in one step: 2 on a single GPU learns the same as two GPUs')
    parser.add_argument('--resume', action='store_true', help='save progress in the output folder and continue from it')
    args = parser.parse_args()
    dist.init_process_group('nccl')
    tuner = tuner_class()(args)
    train, held = split(chosen([json.loads(line) for line in args.rows.read_text(encoding='utf-8').splitlines()]))
    checks = json.loads(args.checks.read_text(encoding='utf-8'))
    push = json.loads(args.push.read_text(encoding='utf-8'))
    tests = lines()
    asked = [prompt(t, note(t['he'])) for t in tests]
    requests = [prompt({'history': [], 'he': he}, note(he)) for he in checks]
    ready = tuner.encode([pair for r in train for pair in examples(r)])
    held_rows = {style: tuner.encode([pair for r in held if r['style'] == style for pair in examples(r)]) for style in sorted({r['style'] for r in held})}
    tuner.opening = shared(ready + [row for part in held_rows.values() for row in part])
    tuner.say(f'{len(train)} records to learn, {len(held)} held back, {tuner.opening} opening tokens shared, '
              f'{sum(len(r[0]) - tuner.opening for r in ready):,} other tokens an epoch')
    versions = []

    def written():
        torch.manual_seed(31 + tuner.rank)
        replies = [tuner.write(asked) for _ in range(args.samples)]
        return {'tools': dict(zip(checks, tuner.write(requests, greedy=True))),
                'replies': [dict(t, note=note(t['he']), replies=list(r)) for t, *r in zip(tests, *replies)]}

    def answer(epoch):
        """Everything needed to compare this version with the others, without and with the steering push."""
        files = {push_on: f'answers/{epoch}-{push_on}.json' for push_on in (False, True)}
        missing = [push_on for push_on, name in files.items() if not (args.resume and finished(args.output / name))]
        if missing:
            loss = {style: round(tuner.evaluate(part), 4) for style, part in held_rows.items()}
        for push_on in missing:
            with steered(tuner.core, push) if push_on else nullcontext():
                version = {'epoch': epoch, 'steered': push_on, 'held-out loss': loss, **written()}
            versions.append(version)
            if args.resume:
                (args.output / 'answers').mkdir(exist_ok=True)
                tuner.dump(files[push_on], version)
        if args.resume:  # also those of earlier sessions
            versions[:] = filter(None, map(finished, sorted((args.output / 'answers').glob('*.json'))))
        tuner.dump('versions.json', versions)
        if not missing:
            return
        tuner.say(f'epoch {epoch} held-out loss', json.dumps(loss))
        for version in versions[-2:]:
            for line in version['replies'][::9]:
                tuner.say('   steered' if version['steered'] else '   ', line['he'], '=>', json.dumps(line['replies'][0], ensure_ascii=False))

    def after(epoch):
        tuner.save('adapter' if epoch == args.epochs else f'adapter-epoch-{epoch}')
        answer(epoch)

    tuner.model.eval()
    with tuner.model.disable_adapter():
        tuner.same(ready[:6])
    tuner.model.train()
    tuner.checkpointing(True)
    tuner.fits(ready, BUDGET)
    tuner.model.eval()
    tuner.checkpointing(False)
    with tuner.model.disable_adapter():
        answer(0)
    tuner.model.train()
    tuner.checkpointing(True)
    tuner.dump('report.json', tuner.fit('humor', ready, args.rate, BUDGET, epochs=args.epochs, after=after, share=args.share,
                                        progress=Progress(args.output / 'progress') if args.resume else None))
    dist.destroy_process_group()


if __name__ == '__main__':
    main()
