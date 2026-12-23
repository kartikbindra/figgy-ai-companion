"""LoRA fit over cached assistant positions on the frozen final MLP."""
import argparse
import json
import math
import torch
from torch.nn import functional as F

from .data import DATA
from .features import identity, project, SPLITS
from .model import BASE, REV, digest, folder_for, load_base


def train(name, epochs=12, rank=8, seed=41):
    from peft import LoraConfig, get_peft_model
    folder = folder_for(name)
    if folder.exists():
        raise FileExistsError('Choose a fresh name to preserve prior runs.')
    torch.manual_seed(seed)
    data = torch.load(DATA / 'features.pt', map_location='cpu', weights_only=True)
    if data['stamp'] != identity():
        raise ValueError('Corpus or prompt changed. Regenerate features.')
    base = load_base()
    base.name_or_path = BASE
    base.config.name_or_path = BASE
    config = LoraConfig(r=rank, lora_alpha=rank * 2, target_modules=['layers.23.mlp.down_proj'],
                        task_type='CAUSAL_LM', bias='none', revision=REV)
    peft = get_peft_model(base, config)
    layer = base.model.layers[-1].mlp.down_proj
    a, b = layer.lora_A.default.float(), layer.lora_B.default.float()
    params = [a.weight, b.weight]
    if {id(p) for p in peft.parameters() if p.requires_grad} != set(map(id, params)):
        raise RuntimeError('Unexpected trainable parameters')
    x, hidden, labels = [data[key] for key in ('x', 'hidden', 'y')]
    train_idx, valid, test = [(data['split'] == i).nonzero().flatten() for i in range(3)]
    # Train on the supervised vocabulary and hard negatives from training only.
    vocab = torch.cat([labels[train_idx], data['rivals'][train_idx].flatten()]).unique()
    head = base.lm_head.weight[vocab].float()
    targets = torch.searchsorted(vocab, labels)
    opt = torch.optim.AdamW(params, lr=.0015)
    history = []

    def updated(idx):
        return hidden[idx] + b(a(x[idx])) * layer.scaling['default']

    @torch.no_grad()
    def validate(idx):
        # Compare each epoch on a fixed reduced vocabulary for early stopping.
        words = torch.cat([labels[idx], data['rivals'][idx].flatten()]).unique()
        logits = base.model.norm(updated(idx)) @ base.lm_head.weight[words].float().T
        return F.cross_entropy(logits, torch.searchsorted(words, labels[idx])).item()

    best, best_epoch, saved = math.inf, 0, None
    for epoch in range(epochs + 1):
        total = 0.
        if epoch:
            for idx in train_idx[torch.randperm(len(train_idx))].split(64):
                opt.zero_grad(set_to_none=True)
                scores = base.model.norm(updated(idx)) @ head.T
                loss = F.cross_entropy(scores, targets[idx])
                loss.backward()
                torch.nn.utils.clip_grad_norm_(params, 1., error_if_nonfinite=True)
                opt.step()
                total += loss.item() * len(idx)
        score = validate(valid)
        history.append(dict(epoch=epoch, sampled_train=total / len(train_idx) if epoch else None,
                            sampled_valid=score))
        print(history[-1], flush=True)
        # Retain a trained candidate even when epoch zero wins, for honest A/B review.
        if epoch and score < best:
            best, best_epoch, saved = score, epoch, [p.detach().clone() for p in params]
        if epoch - best_epoch >= 3:
            break
    if saved is None:
        raise ValueError('No finite trained candidate')
    with torch.no_grad():
        for p, val in zip(params, saved):
            p.copy_(val)
        # Evaluate against the entire vocabulary, including the EOS token.
        full, _ = project(base, updated(slice(None)), labels)
    metrics = {s: dict(tokens=len(idx), base=data['loss'][idx].mean().item(),
                       adapted=full[idx].mean().item())
               for s, idx in zip(SPLITS, (train_idx, valid, test))}
    print(metrics, flush=True)
    peft.save_pretrained(folder, safe_serialization=True, save_embedding_layers=False)
    meta = dict(base=BASE, revision=REV, personality='dark_comedian', seed=seed, rank=rank,
                epoch=best_epoch, corpus=data['stamp'], nll=metrics, history=history,
                trainable=sum(p.numel() for p in params))
    for f in ('adapter_config.json', 'adapter_model.safetensors'):
        meta[f] = digest(folder / f)
    (folder / 'figgy.json').write_text(json.dumps(meta, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('--epochs', type=int, default=12)
    args = parser.parse_args()
    train(args.name, args.epochs)
