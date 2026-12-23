"""Install the private runtime in the ignored artifact tree, or register a tested build."""
import hashlib
import io
import json
import os
import platform
import sys
from urllib.request import urlopen
import zipfile

from . import HOME
from .export import QUANT, QUANT_REPO, QUANT_REV, SHA, manifest
from .model import digest, folder_for
from .runtime import SERVER

BUILD = 'b13171'
ARCHIVE = f'https://github.com/ggml-org/llama.cpp/releases/download/{BUILD}/llama-{BUILD}-bin-win-cpu-x64.zip'
ZIP_SHA = '5d91f747a77f5418ba825ec7f6b7a51c31fdbada720a51ad6ba3c3982525fbef'


def install():
    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
    from huggingface_hub import hf_hub_download
    hf_hub_download(QUANT_REPO, QUANT.name, revision=QUANT_REV, local_dir=QUANT.parent)
    if digest(QUANT) != SHA:
        raise ValueError('Incorrect parent GGUF')
    if not SERVER.exists():
        if os.name != 'nt' or platform.machine().lower() not in ('amd64', 'x86_64'):
            raise RuntimeError(f'Install a matching llama-server build at {SERVER}')
        with urlopen(ARCHIVE, timeout=120) as stream:
            binary = stream.read()
        if hashlib.sha256(binary).hexdigest() != ZIP_SHA:
            raise ValueError('Incorrect llama.cpp archive')
        with zipfile.ZipFile(io.BytesIO(binary)) as archive:
            archive.extractall(HOME / 'llama')
    print(SERVER)


def register(name):
    folder = folder_for(name)
    meta = manifest(name)
    if meta['quant'] != SHA or digest(folder / 'adapter.gguf') != meta['gguf']:
        raise ValueError('Adapter mismatch')
    results = json.loads((folder / 'comparison.json').read_text())
    if not results or any(not r.get(name) or not r.get('base') for r in results):
        raise ValueError('Run evaluation first')
    (folder / 'desktop.enabled').write_text(meta['gguf'])
    print('Available for local testing after restarting Figgy:', name)


if __name__ == '__main__':
    register(sys.argv[1]) if len(sys.argv) > 1 else install()
