"""Text-only, offline loader for the pinned Qwen parent and local PEFT adapters."""
import hashlib
import json
import re

from . import BASE, HOME, REV, STYLE, WEIGHTS


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tokenizer():
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(HOME / 'base', local_files_only=True)


def encode(tok, turns):
    messages = [{'role': 'system', 'content': STYLE}]
    messages.extend({'role': 'user' if i % 2 == 0 else 'assistant', 'content': text}
                    for i, text in enumerate(turns))
    return chat_ids(tok, messages)


def chat_ids(tok, messages):
    return tok.apply_chat_template(messages, tokenize=True, add_generation_prompt=True,
                                   enable_thinking=False, return_dict=False)


def load_base():
    import torch
    from safetensors import safe_open
    from transformers import Qwen3_5ForCausalLM, Qwen3_5TextConfig

    folder = HOME / 'base'
    shard = folder / 'model.safetensors-00001-of-00001.safetensors'
    if digest(shard) != WEIGHTS:
        raise ValueError('Wrong Qwen parent. Run python -m services.comic.sources --model')
    torch.set_num_threads(6)
    config = Qwen3_5TextConfig(**json.loads((folder / 'config.json').read_text())['text_config'])
    with torch.device('meta'):
        model = Qwen3_5ForCausalLM(config)
    # Rebuild non-persistent buffers (rotary frequencies) on the real device.
    model.model.rotary_emb = type(model.model.rotary_emb)(config)
    with safe_open(shard, framework='pt', device='cpu') as weights:
        prefix = 'model.language_model.'
        state = {'model.' + k[len(prefix):]: weights.get_tensor(k)
                 for k in weights.keys() if k.startswith(prefix)}
    state['lm_head.weight'] = state['model.embed_tokens.weight']
    model.load_state_dict(state, strict=True, assign=True)
    if any(b.is_meta for b in model.buffers()):
        raise RuntimeError('Uninitialized Qwen buffers')
    model.requires_grad_(False).eval()
    return model


def folder_for(name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,48}', name) or name in ('base', 'default'):
        raise ValueError('Choose a local adapter name using lowercase letters, digits, - or _.')
    return HOME / 'adapters' / name


def attach(model, name):
    from peft import PeftModel
    folder = folder_for(name)
    meta = json.loads((folder / 'figgy.json').read_text())
    if (meta['base'], meta['revision'], meta['personality']) != (BASE, REV, 'dark_comedian'):
        raise ValueError('Adapter does not match the pinned Dark Comedian parent')
    for f in ('adapter_config.json', 'adapter_model.safetensors'):
        if digest(folder / f) != meta[f]:
            raise ValueError('Damaged adapter ' + name)
    return PeftModel.from_pretrained(model, str(folder), local_files_only=True).eval(), meta
