"""Package the comedian's data and training steps as private Kaggle notebooks, and the humor training as a Colab notebook too.

    python -m services.comic.kaggle build            # write both notebooks, upload nothing
    python -m services.comic.kaggle push data        # clean the datasets on Kaggle (no GPU)
    python -m services.comic.kaggle push picks       # quick check of which replies it would train on
    python -m services.comic.kaggle push trial       # short run on two T4s to check speed and memory
    python -m services.comic.kaggle push train       # the full run
    python -m services.comic.kaggle push compare     # try the trained adapter at several strengths
    python -m services.comic.kaggle push drafts      # several replies to each line in lines.txt
    python -m services.comic.kaggle push prefer      # learn from the marked best and worst replies
    python -m services.comic.kaggle push humor       # train on the written humor set, and compare before and after
    python -m services.comic.kaggle push small-trial # the same for the 2B: a few minutes, to check speed and memory
    python -m services.comic.kaggle push small       # the same for the 2B, in full. Run services.comic.lessons first

Pushing the data notebook again clears its attached Hugging Face secret, so attach it on Kaggle and run it there.
"""
import base64
import csv
from importlib.util import find_spec
import json
import lzma
from pathlib import Path
import shutil
import subprocess
import sys

from . import BASE as SMALL, HOME, REV as SMALL_REVISION
from .data import DATA, REVIEW, clean

OWNER = 'kartikbindra'
BASE = 'huihui-ai/Huihui-Qwen3-8B-abliterated-v2'
REVISION = '7d89db76029281fd8f3e6698a8e30738608105a9'
HERE = Path(__file__).parent
TESTS = HERE.parents[1] / 'apps' / 'figgy-desktop' / 'tests'
HUMOR_KERNEL = 'figgy-comedian-humor-full'  # the 2,000-record trial stays in figgy-comedian-humor
SMALL_KERNEL = 'figgy-comedian-2b-prefer'  # its own name, so the 8B outputs are never overwritten
DATA_KERNEL, TRAIN_KERNEL, COMPARE_KERNEL, DRAFTS_KERNEL, PREFER_KERNEL = 'figgy-comedian-data', 'figgy-comedian-train', 'figgy-comedian-compare', 'figgy-comedian-drafts', 'figgy-comedian-prefer'
# qwen.py only needs these names on Kaggle. The rest of Figgy stays on the laptop.
STUBS = {
    'services/__init__.py': '', 'services/comic/__init__.py': "from pathlib import Path\nHOME = Path('/tmp/figgy-raw')\nBASE = REV = ''\n",
    'services/inference/__init__.py': '', 'services/inference/work.py': 'from collections import namedtuple\nMessage = namedtuple("Message", "role content")\n',
    'services/personality/__init__.py': '', 'services/personality/private_labels.py': 'def hide_private_name(text):\n    return text\n',
    'services/storage/__init__.py': '', 'services/storage/memory.py': (HERE.parent / 'storage' / 'memory.py').read_text(encoding='utf-8'),
    'services/personality/crisis.py': (HERE.parent / 'personality' / 'crisis.py').read_text(encoding='utf-8'),
    'services/providers/__init__.py': '', 'services/providers/ollama.py': "DEFAULT_MODEL = ''\nOllamaRuntime = device_setting = None\n",
}


def written(review=REVIEW):
    """Read the kept training rows of replies.tsv, with the messages they answer."""
    prompts = {}
    for path in DATA.glob('*.jsonl'):
        if path.stem in ('daily', 'everyday', 'oasst'):
            for line in path.read_text(encoding='utf-8').splitlines():
                row = json.loads(line)
                prompts[row['id']] = row['prompt']
    rows = []
    with review.open(encoding='utf-8-sig') as stream:
        for row in csv.DictReader(stream, delimiter='\t', quoting=csv.QUOTE_NONE):
            if row['decision'] == 'keep' and row['split'] == 'train':
                turns = [clean(t) for t in (row['dialogue'] if row['source'] == 'original' else prompts[row['source']]).split(' // ')]
                rows.append(dict(history=turns[:-1], he=turns[-1], reply=clean(row['reply']), mode='normal'))
    return rows


def source(name):
    text = (HERE / name).read_text(encoding='utf-8')
    return text.replace('You are talking to Kartik.', 'You are talking to a friend.').replace("Figgy, Kartik's", "Figgy, a man's").replace('Kartik', 'he')


def notebook(title, notes, cells):
    def cell(kind, text):
        extra = {} if kind == 'markdown' else {'execution_count': None, 'outputs': []}
        return {'cell_type': kind, 'metadata': {}, 'source': text, **extra}
    return {'nbformat': 4, 'nbformat_minor': 5, 'metadata': {'kernelspec': {'name': 'python3', 'display_name': 'Python 3', 'language': 'python'},
                                                             'language_info': {'name': 'python'}},
            'cells': [cell('markdown', f'# {title}\n\n{notes}'), *(cell('code', c) for c in cells)]}


def unpack(files):
    # Compressed, because Kaggle refuses a notebook over about 1 MB.
    packed = base64.b85encode(lzma.compress(json.dumps(files, ensure_ascii=False).encode('utf-8'), preset=9)).decode('ascii')
    return ('from pathlib import Path\nimport base64, json, lzma\nROOT = Path("/tmp/figgy")\nFILES = json.loads(lzma.decompress(base64.b85decode(r"""'
            + packed + '""")))\nfor name, text in FILES.items():\n    path = ROOT / name\n    path.parent.mkdir(parents=True, exist_ok=True)\n'
              '    path.write_text(text, encoding="utf-8")\nprint(len(FILES), "files ready")')


RUN_DATA = '''import os, subprocess, sys
env = dict(os.environ, PYTHONPATH=str(ROOT))
try:
    from kaggle_secrets import UserSecretsClient
    env["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")
    print("HF_TOKEN found. Reddit and CS2 will both be used.")
except Exception as error:
    print("NO HF_TOKEN SECRET. Only Reddit will be used.", type(error).__name__)
subprocess.run([sys.executable, "-u", "-m", "services.comic.corpus", "/kaggle/working"], env=env, check=True)'''

RUN_SETUP = '''import glob, os, subprocess, sys
def run(*command, **options):
    print("$", *command[:6], flush=True)
    subprocess.run(command, check=True, **options)
print(subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout)
run(sys.executable, "-m", "pip", "install", "-q", "-U", "bitsandbytes", "peft")
import importlib.metadata as m
print({p: m.version(p) for p in ("torch", "transformers", "peft", "bitsandbytes", "accelerate")})
from huggingface_hub import snapshot_download
BASE = snapshot_download("%s", revision="%s", local_dir="/tmp/base")
env = dict(os.environ, PYTHONPATH=str(ROOT), TOKENIZERS_PARALLELISM="false", PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True")
OUT = "/kaggle/working"'''

RUN_TRAIN = '''found = glob.glob("/kaggle/input/**/train.jsonl", recursive=True)
print(found)
run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.tune", "--data", os.path.dirname(found[0]), "--base", BASE,
    "--written", str(ROOT / "written.jsonl"), "--checks", str(ROOT / "checks.json"), "--labels", str(ROOT / "labels.json"), "--output", OUT%s, env=env)''' 

RUN_COMPARE = '''found = glob.glob("/kaggle/input/**/adapter/adapter_model.safetensors", recursive=True)
print(found)
run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.compare", "--trained", os.path.dirname(os.path.dirname(found[0])),
    "--base", BASE, "--checks", str(ROOT / "checks.json"), "--labels", str(ROOT / "labels.json"), "--output", OUT, env=env)'''

RUN_DRAFTS = '''run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.drafts", "--base", BASE, "--output", OUT, env=env)'''

RUN_PREFER = '''run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.prefer", "--base", BASE, "--pairs", str(ROOT / "pairs.json"),
    "--checks", str(ROOT / "checks.json"), "--output", OUT, env=env)'''

RUN_HUMOR = '''run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.humor_train", "--base", BASE, "--rows", str(ROOT / "humor_set.jsonl"),
    "--checks", str(ROOT / "checks.json"), "--push", str(ROOT / "push.json"), "--output", OUT, env=env)'''

RUN_CONVERT = '''run("git", "clone", "-q", "--depth", "1", "https://github.com/ggml-org/llama.cpp", "/tmp/llama.cpp")
run(sys.executable, "-m", "pip", "install", "-q", "gguf")
run(sys.executable, "/tmp/llama.cpp/convert_lora_to_gguf.py", OUT + "/adapter", "--base", BASE, "--outtype", "f16", "--outfile", OUT + "/figgy-comedian.gguf")
print(os.path.getsize(OUT + "/figgy-comedian.gguf") / 1e6, "MB")'''


RUN_CONVERT_EPOCHS = '''for path in sorted(glob.glob(OUT + "/adapter-epoch-*")):
    run(sys.executable, "/tmp/llama.cpp/convert_lora_to_gguf.py", path, "--base", BASE, "--outtype", "f16",
        "--outfile", OUT + "/figgy-comedian-" + path.rsplit("-", 1)[1] + ".gguf")'''


RUN_SMALL = '''run("torchrun", "--standalone", "--nproc_per_node=2", "-m", "services.comic.prefer", "--base", BASE, "--pairs", str(ROOT / "pairs.json"),
    "--checks", str(ROOT / "checks.json"), "--output", OUT, "--own"%s, env=env)'''

# The whole model is converted, because llama.cpp may not accept an adapter on Qwen3.5's linear attention layers.
RUN_SMALL_CONVERT = '''run("git", "clone", "-q", "--depth", "1", "https://github.com/ggml-org/llama.cpp", "/tmp/llama.cpp")
run(sys.executable, "-m", "pip", "install", "-q", "gguf")
run("cmake", "-S", "/tmp/llama.cpp", "-B", "/tmp/build", "-DCMAKE_BUILD_TYPE=Release", "-DLLAMA_CURL=OFF", stdout=subprocess.DEVNULL)
run("cmake", "--build", "/tmp/build", "--target", "llama-quantize", "-j", "4", stdout=subprocess.DEVNULL)
for path in sorted(glob.glob(OUT + "/adapter*")):
    name = OUT + "/figgy-2b-" + os.path.basename(path).replace("adapter-epoch-", "pass").replace("adapter", "last") + ".gguf"
    run(sys.executable, "-m", "services.comic.merge", "--base", BASE, "--adapter", path, "--output", "/tmp/merged", env=env)
    run(sys.executable, "/tmp/llama.cpp/convert_hf_to_gguf.py", "/tmp/merged", "--outtype", "f16", "--outfile", "/tmp/merged.gguf")
    run("/tmp/build/bin/llama-quantize", "/tmp/merged.gguf", name, "Q4_K_M")
    print(name, os.path.getsize(name) / 1e6, "MB")'''


COLAB_NOTES = '''Private. Trains Qwen3 8B on the records written for Figgy, on one GPU. It saves to your Google Drive and continues after a cut-off.

1. Check that the GPU is on: **Runtime > Change runtime type > T4 GPU**. A paid L4 works too, and is faster.
2. Check that your Google Drive has about 8 GB free.
3. Choose **Runtime > Run all**, and allow access to your Drive when it asks.
4. Keep this tab open and the computer awake.

**If it stops, or Colab disconnects:** choose **Run all** again, today or on another day. It continues from the last save, so at most about half an hour of training is lost.
It is finished when the last line says **ALL DONE**. Everything is in the Drive folder `figgy-comedian`. Do not rename or empty that folder before then, and do not run two copies at once.'''

# The versions the Kaggle trial ran with.
COLAB_SETUP = '''import os, subprocess, sys
from google.colab import drive
drive.mount("/content/drive")
OUT = "/content/drive/MyDrive/figgy-comedian"
os.makedirs(OUT, exist_ok=True)
def run(*command, **options):
    """Run a command, showing its output here and adding it to log.txt in Drive."""
    print("$", *command[:6], flush=True)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", **options) as job:
        for line in job.stdout:
            print(line, end="", flush=True)
            with open(OUT + "/log.txt", "a", encoding="utf-8") as log:
                log.write(line)
    if job.returncode:
        raise RuntimeError("This step failed. The reason is in the lines above, and in log.txt in your Drive.")
if subprocess.run(["nvidia-smi", "-L"]).returncode:
    raise RuntimeError("No GPU. Choose Runtime > Change runtime type > T4 GPU, then Run all.")
run("nvidia-smi", "-L")
run(sys.executable, "-m", "pip", "install", "-q", "transformers==5.20.2", "peft==0.22.0", "bitsandbytes==0.51.0", "accelerate==1.15.0", "gguf")
import glob
from huggingface_hub import snapshot_download
BASE = snapshot_download("%s", revision="%s", local_dir="/tmp/base")
env = dict(os.environ, PYTHONPATH=str(ROOT), TOKENIZERS_PARALLELISM="false", PYTHONIOENCODING="utf-8", PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True")'''

COLAB_TRAIN = RUN_HUMOR.replace('--nproc_per_node=2', '--nproc_per_node=1').replace('"--output", OUT,', '"--output", OUT, "--share", "2", "--resume",')

COLAB_CONVERT = '''if not os.path.exists("/tmp/llama.cpp/convert_lora_to_gguf.py"):
    run("git", "clone", "-q", "--depth", "1", "https://github.com/ggml-org/llama.cpp", "/tmp/llama.cpp")
for path in sorted(glob.glob(OUT + "/adapter*")):
    name = OUT + "/" + os.path.basename(path).replace("adapter", "figgy-comedian").replace("epoch-", "") + ".gguf"
    run(sys.executable, "/tmp/llama.cpp/convert_lora_to_gguf.py", path, "--base", BASE, "--outtype", "f16", "--outfile", name)
drive.flush_and_unmount()
print("ALL DONE. The results are in the figgy-comedian folder of your Google Drive.")'''


def colab(files):
    """The humor training for one Colab GPU. He uploads and runs this file himself."""
    book = notebook('Figgy comedian: written humor set, on Colab', COLAB_NOTES, [unpack(files), COLAB_SETUP % (BASE, REVISION), COLAB_TRAIN, COLAB_CONVERT])
    book['metadata'].update(accelerator='GPU', colab={'provenance': [], 'gpuType': 'T4'})
    path = HOME / 'colab' / 'figgy-comedian-colab.ipynb'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(book, indent=1), encoding='utf-8')
    print(path, f'{path.stat().st_size / 1000:.0f} KB')


def build():
    shared = {**STUBS, **{f'services/comic/{n}': source(n) for n in ('data.py', 'sources.py', 'comebacks.py', 'corpus.py', 'qwen.py', 'sums.py', 'references.py', 'references.txt')}}
    rows = written()
    checks = [r['text'] for name in ('vague-requests', 'vague-holdout') for r in json.loads((TESTS / f'{name}.json').read_text(encoding='utf-8'))]
    training = {**shared, **{f'services/comic/{n}': source(n) for n in ('tune.py', 'tool_rows.py', 'compare.py', 'drafts.py', 'lines.txt', 'prefer.py', 'merge.py')},
                'written.jsonl': ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), 'checks.json': json.dumps(checks),
                'labels.json': (DATA / 'judge_labels.json').read_text(encoding='utf-8')}
    books = {
        'data': (DATA_KERNEL, notebook('Figgy comedian: clean the data', 'Private. Cleans two public chat datasets for a comedy fine-tune. Slurs, threats, sexual '
                 'content, strong swearing, contact details and usernames are removed before anything is saved.\n\n'
                 'Attach a Kaggle secret named `HF_TOKEN` (Add-ons, then Secrets) to include the gated CS2 set.', [unpack(shared), RUN_DATA]), {}),
    }
    for name, extra in (('picks', ', "--trial", "--picks"'), ('trial', ', "--trial"'), ('train', '')):
        books[name] = (TRAIN_KERNEL + ('' if name == 'train' else '-trial'), notebook(
            f'Figgy comedian: {name}', 'Private QLoRA fine-tune of Qwen3 8B on two T4s.', [unpack(training), RUN_SETUP % (BASE, REVISION), RUN_TRAIN % extra, *([] if name == 'picks' else [RUN_CONVERT])]),
            {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4', 'kernel_sources': [f'{OWNER}/{DATA_KERNEL}']})
    books['compare'] = (COMPARE_KERNEL, notebook('Figgy comedian: compare strengths', 'Private. Tries the trained adapter at several strengths.',
                                                 [unpack(training), RUN_SETUP % (BASE, REVISION), RUN_COMPARE]),
                        {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4', 'kernel_sources': [f'{OWNER}/{TRAIN_KERNEL}']})
    books['drafts'] = (DRAFTS_KERNEL, notebook('Figgy comedian: drafts', 'Private. The untouched model answers written lines several times.',
                                               [unpack(training), RUN_SETUP % (BASE, REVISION), RUN_DRAFTS]),
                       {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4'})
    pairs = DATA / 'pairs.json'
    chosen = {**training, 'pairs.json': pairs.read_text(encoding='utf-8') if pairs.exists() else '[]'}
    books['prefer'] = (PREFER_KERNEL, notebook('Figgy comedian: learn from its best replies', 'Private DPO fine-tune of Qwen3 8B on two T4s.',
                                               [unpack(chosen), RUN_SETUP % (BASE, REVISION), RUN_PREFER, RUN_CONVERT, RUN_CONVERT_EPOCHS]),
                       {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4'})
    humor = DATA.parent / 'humor_set' / 'humor_set.jsonl'
    push = DATA.parent / 'steering8b' / 'kept.json'  # the roast steering he asked to keep
    if humor.exists() and push.exists():
        written_set = {**{k: v for k, v in training.items() if k not in ('labels.json', 'written.jsonl')}, 'humor_set.jsonl': humor.read_text(encoding='utf-8'), 'push.json': push.read_text(encoding='utf-8'),
                       **{f'services/comic/{n}': source(n) for n in ('humor_train.py', 'trial_lines.txt')}}
        books['humor'] = (HUMOR_KERNEL, notebook('Figgy comedian: written humor set', 'Private QLoRA fine-tune of Qwen3 8B on two T4s, on records written for Figgy.',
                                                 [unpack(written_set), RUN_SETUP % (BASE, REVISION), RUN_HUMOR, RUN_CONVERT, RUN_CONVERT_EPOCHS]),
                          {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4'})
        colab(written_set)
    small = DATA / 'small_pairs.json'
    # The mined Reddit rows are only for the 8B's comeback detector.
    lessons = {**{k: v for k, v in training.items() if k not in ('labels.json', 'written.jsonl')},
               'pairs.json': small.read_text(encoding='utf-8') if small.exists() else '[]'}
    for name, extra in (('small-trial', ', "--trial"'), ('small', '')):
        books[name] = (SMALL_KERNEL + ('-trial' if extra else ''), notebook(
            f'Figgy comedian 2B: {name}', 'Private preference fine-tune of Qwen3.5 2B on two T4s.',
            [unpack(lessons), RUN_SETUP % (SMALL, SMALL_REVISION), RUN_SMALL % extra, RUN_SMALL_CONVERT]),
            {'enable_gpu': True, 'machine_shape': 'NvidiaTeslaT4'})
    for name, (slug, book, extra) in books.items():
        folder = HOME / 'kaggle' / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{slug}.ipynb').write_text(json.dumps(book, indent=1), encoding='utf-8')
        (folder / 'kernel-metadata.json').write_text(json.dumps({
            'id': f'{OWNER}/{slug}', 'title': slug, 'code_file': f'{slug}.ipynb', 'language': 'python', 'kernel_type': 'notebook',
            'is_private': True, 'enable_gpu': False, 'enable_internet': True, 'dataset_sources': [], 'competition_sources': [],
            'kernel_sources': [], **extra}, indent=1), encoding='utf-8')
        print(folder, f'{(folder / f"{slug}.ipynb").stat().st_size / 1000:.0f} KB')
    print(len(rows), 'written rows,', len(checks), 'tool checks')


def main():
    build()
    if sys.argv[1:2] == ['push']:
        name = sys.argv[2]
        # The Kaggle tool belongs to the main Python install, not to Figgy's own environment.
        python = sys.executable if find_spec('kaggle') else shutil.which('python')
        command = [python, '-m', 'kaggle', 'kernels', 'push', '-p', str(HOME / 'kaggle' / name)]
        subprocess.run(command + ([] if name == 'data' else ['--accelerator', 'NvidiaTeslaT4']), check=True)


if __name__ == '__main__':
    main()
