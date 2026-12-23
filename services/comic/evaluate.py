"""Same held-out prompts and greedy decoding for each local runtime."""
import json
import threading

from services.inference.work import Message, GenerationOptions
from . import STYLE
from .data import read_rows
from .model import folder_for
from .runtime import ComicRuntime


def compare(name):
    rows = read_rows('test')
    for mode in ('base', name):
        runtime = ComicRuntime(mode)
        try:
            for row in rows:
                messages = [Message('system', STYLE)] + [
                    Message('assistant' if i % 2 else 'user', turn) for i, turn in enumerate(row['turns'])]
                runtime.count_tokens(messages)
                out = []
                result = runtime.generate(messages, 0, 72, threading.Event(), out.append, options=GenerationOptions())
                row[mode] = ''.join(out)
                row[mode + '_seconds'] = round(result.seconds, 2)
                row[mode + '_finish'] = result.stop_reason
                print(mode, row['kind'], row[mode], flush=True)
        finally:
            runtime.close()
    (folder_for(name) / 'comparison.json').write_text(json.dumps(rows, indent=2))


if __name__ == '__main__':
    import sys
    compare(sys.argv[1])
