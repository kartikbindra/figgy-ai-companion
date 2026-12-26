"""Add a trained adapter to the original weights, so llama.cpp can convert the result like any other checkpoint.

    python -m services.comic.merge --base DIR --adapter DIR --output DIR
"""
import argparse
import json
from pathlib import Path
import shutil


def merge(base, adapter, output):
    """Write a full copy of `base` with the adapter added. Return how many weights changed."""
    from safetensors import safe_open
    from safetensors.torch import load_file, save_file
    settings = json.loads((adapter / 'adapter_config.json').read_text(encoding='utf-8'))
    scale, parts = settings['lora_alpha'] / settings['r'], {}
    for name, value in load_file(adapter / 'adapter_model.safetensors').items():
        layer, side = name.removeprefix('base_model.model.').rsplit('.lora_', 1)
        # Qwen3.5 checkpoints also hold a vision model, so the text layers sit one level deeper.
        parts.setdefault(layer.replace('model.', 'model.language_model.', 1) + '.weight', {})[side[0]] = value.float()
    output.mkdir(parents=True, exist_ok=True)
    changed = set()
    for path in sorted(base.iterdir()):
        if path.suffix == '.safetensors':
            weights = {}
            with safe_open(path, 'pt') as shard:
                for key in shard.keys():
                    weights[key] = shard.get_tensor(key)
                    if key in parts:
                        delta = scale * parts[key]['B'] @ parts[key]['A']
                        weights[key] = (weights[key].float() + delta).to(weights[key].dtype).contiguous()
                        changed.add(key)
            save_file(weights, output / path.name, metadata={'format': 'pt'})
        elif path.is_file():
            shutil.copy(path, output / path.name)
    if changed != set(parts):
        raise ValueError(f'The adapter does not fit these weights: {sorted(set(parts) - changed)[:3]}')
    return len(changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base', 'adapter', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    print(merge(args.base, args.adapter, args.output), 'weights changed')


if __name__ == '__main__':
    main()
