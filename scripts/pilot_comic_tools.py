"""Check the Dark Comedian's tool choices on the real local model. Nothing is executed.

Start Ollama first, then run: python -m scripts.pilot_comic_tools [--part 1/3] [--all] [--holdout | --jobs]
"""
import argparse
import json
from pathlib import Path
import subprocess
import threading
import time

from services.agent.loop import is_job
from services.comic import qwen
from services.home import ROOT
from services.inference.work import GenerationOptions

SCORE = ROOT / 'apps' / 'figgy-desktop' / 'tests' / 'score.mjs'


def score(calls, kind=None):
    output = subprocess.run(['node', str(SCORE), *(['--' + kind] if kind else [])], input=json.dumps(calls).encode(), capture_output=True, check=True)
    return json.loads(output.stdout)


def ask(runtime, text):
    reply, calls, result, _ = qwen.answer(runtime, text, (), (), threading.Event(), lambda _text: None, tools=True,
                                          options=GenerationOptions(qwen.TEMPERATURE, context_window=runtime.companion_context))
    return (calls or [None])[0], reply, result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--part', default='1/1')
    parser.add_argument('--all', action='store_true', help='Also send requests the desktop parser already handles')
    parser.add_argument('--holdout', action='store_true', help='Use the separate holdout requests')
    parser.add_argument('--jobs', action='store_true', help='Use the requests about to-dos and files, and chat that only sounds like them')
    parser.add_argument('--save', type=Path)
    args = parser.parse_args()
    kind = 'holdout' if args.holdout else 'jobs' if args.jobs else None
    part, parts = map(int, args.part.split('/'))
    pending = [row['text'] for row in score({}, kind) if args.all or row['by'] == 'model'][part - 1::parts]
    runtime = qwen.runtime()
    runtime.check_model()
    calls, replies, seconds = {}, {}, []
    for text in pending:
        started = time.monotonic()
        call, replies[text], result = ask(runtime, text)
        seconds.append(time.monotonic() - started)
        if call and is_job(call['name'], text):
            call = {**call, 'name': 'do_task'}
        if call:
            calls[text] = call
        print(f'{seconds[-1]:5.1f}s  {text}\n        {json.dumps(call, ensure_ascii=False) if call else replies[text]}', flush=True)
    rows = [row for row in score(calls, kind) if row['text'] in pending]
    for row in rows:
        if not row['ok']:
            print('MISS', row['text'], '| expected', row['expect'], '| got', row['command'], '| model', calls.get(row['text']))
    wanted = [row for row in rows if row['expect']]
    chat = [row for row in rows if not row['expect']]
    print(f"requests {sum(r['ok'] for r in wanted)}/{len(wanted)}, ordinary chat left alone {sum(r['ok'] for r in chat)}/{len(chat)}, "
          f"median {sorted(seconds)[len(seconds) // 2]:.1f}s, first {seconds[0]:.1f}s")
    if args.save:
        args.save.write_text(json.dumps({'calls': calls, 'replies': replies}, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
