"""Merge a LoRA trained on this Mac into the base model and load it into Ollama under a new name. The original is not changed.

    python -m services.mean.training.export .artifacts/mean/adapters/NAME/epoch-1 figgy-mean

Ollama no longer accepts LoRA files, so this writes a whole model. It keeps the tokenizer and settings of the installed
base model, and needs `llama-quantize` from llama.cpp (brew install llama.cpp).
"""
import argparse
import json
from pathlib import Path
import re
import subprocess

from services.providers.ollama import DEFAULT_MODEL

from .. import HOME

BASE = HOME / 'models' / 'base'
PARTS = {'attn_q': 'self_attn.q_proj', 'attn_k': 'self_attn.k_proj', 'attn_v': 'self_attn.v_proj', 'attn_output': 'self_attn.o_proj',
         'ffn_gate': 'mlp.gate_proj', 'ffn_up': 'mlp.up_proj', 'ffn_down': 'mlp.down_proj', 'attn_q_norm': 'self_attn.q_norm',
         'attn_k_norm': 'self_attn.k_norm', 'attn_norm': 'input_layernorm', 'ffn_norm': 'post_attention_layernorm'}
WHOLE = {'token_embd.weight': 'model.embed_tokens.weight', 'output_norm.weight': 'model.norm.weight', 'output.weight': 'lm_head.weight'}


def original_name(name):
    """blk.3.ffn_up.weight in Ollama's file is model.layers.3.mlp.up_proj.weight in the base model."""
    if name in WHOLE:
        return WHOLE[name]
    layer, part = re.fullmatch(r'blk\.(\d+)\.(\w+)\.weight', name).groups()
    return f'model.layers.{layer}.{PARTS[part]}.weight'


def current_file():
    shown = subprocess.run(['ollama', 'show', '--modelfile', DEFAULT_MODEL], capture_output=True, text=True, check=True).stdout
    lines = [line for line in shown.splitlines() if not line.startswith('#')]
    at = next(i for i, line in enumerate(lines) if line.startswith('FROM '))
    return Path(lines[at][5:]), lines, at


def convert(adapter, source, output, strength=1.):
    import gguf
    import mlx.core as mx
    import numpy as np
    mx.set_default_device(mx.cpu)
    scale = json.loads((adapter / 'adapter_config.json').read_text())['lora_parameters']['scale'] * strength
    trained = mx.load(str(adapter / 'adapters.safetensors'))
    shards = json.loads((BASE / 'model.safetensors.index.json').read_text())['weight_map']
    loaded = {name: mx.load(str(BASE / name)) for name in set(shards.values())}  # read from disk only when used
    old = gguf.GGUFReader(str(source))
    writer = gguf.GGUFWriter(str(output), old.fields['general.architecture'].contents())
    for field in old.fields.values():
        if not field.name.startswith('GGUF.') and field.name not in ('general.architecture', 'general.file_type', 'general.quantization_version'):
            kind = field.types[0]
            writer.add_key_value(field.name, field.contents(), kind, field.types[-1] if kind == gguf.GGUFValueType.ARRAY else None)
    writer.add_file_type(gguf.LlamaFileType.MOSTLY_F16)
    kinds = {}
    for tensor in old.tensors:
        shape = tuple(int(n) for n in reversed(tensor.shape))
        kinds[tensor.name] = np.float16 if len(shape) == 2 else np.float32
        writer.add_tensor_info(tensor.name, shape, np.dtype(kinds[tensor.name]), int(np.prod(shape)) * kinds[tensor.name]().nbytes)
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_ti_data_to_file()
    merged = 0
    for tensor in old.tensors:
        name = original_name(tensor.name)
        weight = loaded[shards[name]].pop(name).astype(mx.float32)
        layer = name.removesuffix('.weight')
        if f'{layer}.lora_a' in trained:
            a, b = trained[f'{layer}.lora_a'].astype(mx.float32), trained[f'{layer}.lora_b'].astype(mx.float32)
            weight, merged = weight + scale * (a @ b).T, merged + 1
        assert weight.shape == tuple(int(n) for n in reversed(tensor.shape)), name
        writer.write_tensor_data(np.array(weight).astype(kinds[tensor.name]))
    writer.close()
    if merged * 2 != len(trained):
        raise SystemExit(f'Only {merged} of {len(trained) // 2} trained layers were merged.')
    print('merged', merged, 'layers', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('adapter', type=Path)
    parser.add_argument('name')
    parser.add_argument('--strength', type=float, default=1., help='Below 1 weakens the training')
    args = parser.parse_args()
    listed = subprocess.run(['ollama', 'list'], capture_output=True, text=True, check=True).stdout
    if any(line.split(':')[0] == args.name for line in listed.splitlines()):
        parser.error(f'Ollama already has {args.name}. Pick another name.')
    folder = HOME / 'models' / f'export-{args.name}'
    folder.mkdir(parents=True)
    source, lines, at = current_file()
    full, small = folder / 'full.gguf', folder / 'q4.gguf'
    convert(args.adapter, source, full, args.strength)
    with (folder / 'quantize.log').open('w') as log:
        subprocess.run(['llama-quantize', str(full), str(small), 'Q4_K_M', '6'], check=True, stdout=log, stderr=log)
    full.unlink()
    lines[at] = 'FROM ./q4.gguf'
    (folder / 'Modelfile').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    subprocess.run(['ollama', 'create', args.name, '-f', 'Modelfile'], cwd=folder, check=True, capture_output=True)
    small.unlink()  # Ollama keeps its own copy
    print('Loaded', args.name, 'into Ollama.')


if __name__ == '__main__':
    main()
