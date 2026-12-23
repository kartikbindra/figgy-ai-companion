"""CPU prefill, once per corpus. Only a final MLP down projection will change."""
import torch
from .data import DATA, read_rows
from .model import WEIGHTS, STYLE, digest, encode, load_base, tokenizer

SPLITS = ('train', 'valid', 'test')


def identity():
    return dict(weights=WEIGHTS, style=STYLE,
                splits={s: digest(DATA / (s + '.jsonl')) for s in SPLITS})


def example(tok, row):
    prefix = encode(tok, row['turns'])
    answer = tok.encode(row['reply'], add_special_tokens=False) + [tok.eos_token_id]
    if len(prefix) + len(answer) > 384:
        raise ValueError('Oversized example. Shorten the reviewed row.')
    return prefix + answer[:-1], [-100] * (len(prefix) - 1) + answer


@torch.no_grad()
def prefill(model, tok, rows):
    # Right padding comes after all scored positions. Attention is causal and
    # Gated DeltaNet is recurrent. No batch member can see another dialogue.
    examples = [example(tok, row) for row in rows]
    pad = torch.nn.utils.rnn.pad_sequence
    ids = pad([torch.tensor(i) for i, _ in examples], batch_first=True)
    labels = pad([torch.tensor(l) for _, l in examples], batch_first=True, padding_value=-100)
    positions = torch.arange(ids.size(1))[None, :]
    h = model.model.embed_tokens(ids).float()
    rope = model.model.rotary_emb(h, positions.expand(3, 1, -1))
    mask = torch.ones(ids.size(1), ids.size(1), dtype=torch.bool).tril()[None, None]
    inputs = []

    def capture(module, args):
        inputs.append(args[0])

    handle = model.model.layers[-1].mlp.down_proj.register_forward_pre_hook(capture)
    try:
        for layer in model.model.layers:
            # Only materialize one layer in fp32 at a time on low-RAM CPUs.
            weights = {name: p.float() for name, p in layer.named_parameters()}
            parts = []
            for batch in h.split(6):
                parts.append(torch.func.functional_call(layer, weights, (batch,), dict(
                    position_embeddings=rope, position_ids=positions,
                    attention_mask=mask if layer.block_type == 'full_attention' else None,
                    use_cache=False)))
            h = torch.cat(parts)
            del weights, parts
            print('.', end='', flush=True)
    finally:
        handle.remove()
    keep = labels != -100
    tag = torch.tensor([r['split_id'] for r in rows])
    return dict(x=torch.cat(inputs)[keep], hidden=h[keep], y=labels[keep],
                split=tag[:, None].expand_as(labels)[keep])


@torch.no_grad()
def project(model, h, labels, k=32):
    # Stream the full LM head in vocabulary chunks. Exact NLL plus strongest rivals.
    x = model.model.norm(h)
    scores = x.new_full((len(x), k), -torch.inf)
    indices = torch.zeros_like(scores, dtype=torch.long)
    normalizer = scores[:, 0].clone()
    targets = x.new_zeros(len(x))
    offset = 0
    for block in model.lm_head.weight.split(8192):
        logits = x @ block.float().T
        normalizer = torch.logaddexp(normalizer, logits.logsumexp(1))
        rows = (labels >= offset) & (labels < offset + len(block))
        targets[rows] = logits[rows, labels[rows] - offset]
        values, ids = logits.topk(k)
        scores, order = torch.cat((scores, values), 1).topk(k)
        indices = torch.cat((indices, ids + offset), 1).gather(1, order)
        offset += len(block)
    return normalizer - targets, indices


def main():
    stamp = identity()
    tok = tokenizer()
    model = load_base()
    rows = [dict(row, split_id=i) for i, name in enumerate(SPLITS) for row in read_rows(name)]
    chunks = [prefill(model, tok, rows[i:i+160]) for i in range(0, len(rows), 160)]
    batch = {k: torch.cat([c[k] for c in chunks]) for k in chunks[0]}
    print('\nScoring', len(batch['y']), 'answer tokens', flush=True)
    loss, rivals = project(model, batch['hidden'], batch['y'])
    torch.save(dict(stamp=stamp, loss=loss, rivals=rivals, **batch), DATA / 'features.pt')
    print('Base NLL', [loss[batch['split'] == i].mean().item() for i in range(3)])


if __name__ == '__main__':
    main()
