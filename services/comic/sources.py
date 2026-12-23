"""Pinned public inputs. Keep original source cards and attribution next to the data."""
import os

from . import BASE, HOME, REV

SOURCES = {
    'daily': ('3nesdeniz/english-daily-dialogues-10k', '97e96d244d20c8970ac5be707cb89e5f94253357',
              'data/train.parquet', 'CC-BY-4.0'),
    'everyday': ('HuggingFaceTB/everyday-conversations-llama3.1-2k', '14f543216b9ba42b6b951dc5bd199460d193b162',
                 'data/train_sft-00000-of-00001.parquet', 'Apache-2.0'),
    'oasst': ('OpenAssistant/oasst1', 'fdf72ae0827c1cda404aff25b6603abec9e3399b',
              'data/train-00000-of-00001-b42a775f407cee45.parquet', 'Apache-2.0'),
    'jokes': ('gorovuha/CleanComedy', '6d96f4245733080cd7bfb787d013add85492d4ea',
              'train/en/clean_comedy_en_text.csv', 'CC-BY-4.0'),
}


def fetch(model=False):
    os.environ.setdefault('HF_HUB_DISABLE_XET', '1')
    from huggingface_hub import snapshot_download
    if model:
        snapshot_download(BASE, revision=REV, local_dir=HOME / 'base')
        return
    for key, (repo, revision, filename, _) in SOURCES.items():
        snapshot_download(repo, repo_type='dataset', revision=revision, local_dir=HOME / 'raw' / key,
                          allow_patterns=[filename, 'README.md', 'LICENSE', 'CITATION.cff'])


if __name__ == '__main__':
    import sys
    fetch('--model' in sys.argv)
