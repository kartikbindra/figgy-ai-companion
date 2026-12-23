"""Try the trained adapter at several strengths on Kaggle, because full strength can drown the base model's wit.

Each blend writes several replies to every everyday line. The comeback probe scores them, and tool requests are rerun.
"""
import argparse
import json
import os
from pathlib import Path

import torch
import torch.distributed as dist

from . import qwen
from .tune import OPENERS, Tuner, chat, train_probe

# (saved adapter, strength). Strength 0 is the untouched model.
BLENDS = [('adapter', 0.), ('adapter', .3), ('adapter', .5), ('adapter', .7), ('adapter-stage-one', .5)]
SAMPLES = 8


def set_strength(model, strength):
    """Scale every adapter layer and return how many were changed."""
    changed = 0
    for module in model.modules():
        if isinstance(getattr(module, 'scaling', None), dict) and 'default' in module.scaling:
            module.scaling['default'] = strength
            changed += 1
    return changed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trained', type=Path, required=True)
    parser.add_argument('--checks', type=Path, required=True)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    dist.init_process_group('nccl')
    tuner = Tuner(args)
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file
    labels = json.loads(args.labels.read_text(encoding='utf-8'))
    checks = json.loads(args.checks.read_text(encoding='utf-8'))
    tuner.model.eval()
    with tuner.model.disable_adapter():
        _, thoughts = tuner.judge(labels, layers=(18, 22, 26))
        probe, how, _ = train_probe(thoughts, [r['good'] for r in labels])
    tuner.say('probe', how)
    asks = [(mode, line) for line in OPENERS for mode in qwen.MODES]
    prompts = [chat(qwen.persona(mode), [], line) for mode, line in asks for _ in range(SAMPLES)]
    requests = [chat(qwen.persona('normal') + qwen.TOOL_RULES, [], text, True) for text in checks]
    results, loaded = [], None
    for name, strength in BLENDS:
        if name != loaded:
            outcome = set_peft_model_state_dict(tuner.model, load_file(args.trained / name / 'adapter_model.safetensors'))
            if outcome.unexpected_keys:
                raise ValueError(f'{name} does not fit this model: {outcome.unexpected_keys[:3]}')
            loaded = name
        layers = set_strength(tuner.model, strength)
        torch.manual_seed(11 + tuner.rank)
        replies = tuner.write(prompts)
        # Strength 0 was already scored on tools by the training run.
        tools = tuner.write(requests, greedy=True) if strength else []
        rows = [{'he': asks[i // SAMPLES][1], 'mode': asks[i // SAMPLES][0], 'reply': reply} for i, reply in enumerate(replies)]
        with tuner.model.disable_adapter():
            scores = tuner.judge(rows, probe=probe)
        results.append({'adapter': name, 'strength': strength, 'mean score': sum(scores) / len(scores),
                        'replies': [dict(r, score=round(s, 3)) for r, s in zip(rows, scores)],
                        'tools': {text: reply for text, reply in zip(checks, tools)}})
        tuner.dump('blends.json', results)
        tuner.say(name, strength, f'{layers} layers, mean probe score {results[-1]["mean score"]:.3f}')
    dist.destroy_process_group()


if __name__ == '__main__':
    main()
