"""Hold one conversation with the real local Dark Comedian and measure echoing and repeated jokes.

Start Ollama first, then run: python -m scripts.pilot_comic_talk [--script 2]
"""
import argparse
import json
import threading
import time

from services.comic import qwen
from services.inference.work import GenerationOptions

SCRIPTS = {
    1: ["I just paid for a yearly gym membership", "I'm going to learn the violin this month too", "ordered pizza for the third night in a row",
        "I skipped the gym today, my knee felt weird", "you're a rubbish comedian", "my girlfriend dumped me and I feel awful",
        "what is the capital of Australia?", "I'm thinking of buying a drum kit", "I got a 92 on my DSP exam", "apologise to me"],
    2: ["I'm going to wake up at 5 am every day from tomorrow", "I bought a planner to get organised", "woke up at 11", "I lost the planner",
        "my boss said my report was fine", "you know nothing about me", "I'm starting a podcast", "how many bones does an adult human have?",
        "I cried at an advert for insurance", "I think I'm finally getting my life together"],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--script', type=int, choices=SCRIPTS, default=1)
    args = parser.parse_args()
    runtime = qwen.runtime()
    runtime.check_model()
    turns, echoes, repeats, words, seconds = [], 0, 0, [], []
    for text in SCRIPTS[args.script]:
        started = time.monotonic()
        reply, calls = qwen.answer(runtime, text, turns, (), threading.Event(), lambda _text: None, tools=True,
                                   options=GenerationOptions(qwen.TEMPERATURE, context_window=runtime.companion_context))[:2]
        seconds.append(time.monotonic() - started)
        earlier = [turn['outputs']['reply'] for turn in turns]
        echo, repeat = qwen.echoes(reply, text), qwen.recycles(reply, earlier)
        echoes, repeats = echoes + echo, repeats + repeat
        words.append(len(reply.split()))
        print(f"{seconds[-1]:5.1f}s {'ECHO ' if echo else ''}{'REPEAT ' if repeat else ''}> {text}\n        {json.dumps(calls) if calls else reply}", flush=True)
        turns.append({'status': 'complete', 'outputs': {'reply': reply}, 'request': {'prompt': text},
                      **({'tool': calls[0]} if calls else {})})
    print(f'echoes {echoes}, repeated phrasing {repeats}, mean words {sum(words) / len(words):.0f}, '
          f'tool calls {sum("tool" in t for t in turns)}, median {sorted(seconds)[len(seconds) // 2]:.1f}s')


if __name__ == '__main__':
    main()
