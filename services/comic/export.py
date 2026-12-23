"""Export the one supported PEFT target to a small unmerged llama.cpp adapter."""
import json

from .model import BASE, REV, digest, folder_for
from . import HOME

QUANT_REPO = 'mradermacher/Huihui-Qwen3.5-2B-abliterated-GGUF'
QUANT_REV = '7f5aee7d2dc4df18bd67eab85ea81e0bc2e98a2c'
QUANT = HOME / 'gguf' / 'Huihui-Qwen3.5-2B-abliterated.Q4_K_M.gguf'
SHA = 'aa25eea787afe56a097268f7ed3460cb623e1901d2e89cd2b654cabb42f80636'


def manifest(name):
    folder = folder_for(name)
    meta = json.loads((folder / 'figgy.json').read_text())
    if (meta['base'], meta['revision'], meta['personality']) != (BASE, REV, 'dark_comedian'):
        raise ValueError('Adapter does not match the pinned Dark Comedian parent')
    return meta


def export(name, scale=1.0):
    import gguf
    from safetensors.numpy import load_file
    folder = folder_for(name)
    meta = manifest(name)
    for f in ('adapter_config.json', 'adapter_model.safetensors'):
        if digest(folder / f) != meta[f]:
            raise ValueError('Damaged adapter ' + name)
    tensors = load_file(folder / 'adapter_model.safetensors')
    config = json.loads((folder / 'adapter_config.json').read_text())
    rank = config['r']
    path = folder / 'adapter.gguf'
    if not 0 < scale <= 1 or path.exists():
        raise ValueError('Use a new export folder and scale in (0, 1].')
    writer = gguf.GGUFWriter(path, 'qwen35')
    writer.add_type(gguf.GGUFType.ADAPTER)
    writer.add_string('adapter.type', 'lora')
    writer.add_float32('adapter.lora.alpha', float(config['lora_alpha']) * scale)
    for letter, size in [('A', (rank, 6144)), ('B', (2048, rank))]:
        weight = tensors.pop(f'base_model.model.model.layers.23.mlp.down_proj.lora_{letter}.weight')
        if weight.shape != size:
            raise ValueError('Unexpected LoRA shape')
        writer.add_tensor('blk.23.ffn_down.weight.lora_' + letter.lower(), weight.astype('float32'))
    if tensors:
        raise ValueError('Unsupported extra LoRA tensors')
    writer.write_header_to_file()
    writer.write_kv_data_to_file()
    writer.write_tensors_to_file()
    writer.close()
    meta.update(gguf=digest(path), quant=SHA, deployment_scale=scale)
    (folder / 'figgy.json').write_text(json.dumps(meta, indent=2))
    print(path)


def variant(parent, name, scale):
    import shutil
    src, dst = folder_for(parent), folder_for(name)
    dst.mkdir(exist_ok=False)
    for f in ('adapter_config.json', 'adapter_model.safetensors', 'figgy.json'):
        shutil.copyfile(src / f, dst / f)
    export(name, scale)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('--scale', type=float, default=1.)
    parser.add_argument('--from-run')
    args = parser.parse_args()
    if args.from_run:
        variant(args.from_run, args.name, args.scale)
    else:
        export(args.name, args.scale)
