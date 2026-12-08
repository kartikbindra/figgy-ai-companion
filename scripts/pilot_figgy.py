"""Record real Ollama conversations for independent persona and sampling review.

Uses authored review scenarios and a separate JSONL file; never touches user chats
or learns facts. Requires an already running Ollama server and installed model.
"""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services.conversations.service import CompanionService
from services.inference.runtime import STATE_DIR
from services.inference.work import GenerationOptions
from services.personality.compose import COMPANION_PROFILE_HASH, PROFILE_VERSION, Personality
from services.personality.profiles import PROFILES
from services.providers.ollama import OllamaRuntime


CASES = {
    'ordinary': ('How many minutes are in two and a half hours?',),
    'listening': ("I've had a draining day. I just want to vent, without jokes or a plan.",),
    'playful': ('My printer stopped working right before a meeting. Give me a little playful commentary.',),
    'continuity': (
        'I am choosing between a pottery class on Tuesday and a photography walk on Sunday. The walk is cheaper.',
        'I prefer being outside, but I am worried I will not know anyone.',
        'No more advice for now. Which one did I say was cheaper?',
    ),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--personas', nargs='+', choices=list(PROFILES), default=list(PROFILES))
    parser.add_argument('--cases', nargs='+', choices=list(CASES), default=list(CASES))
    parser.add_argument('--temperatures', nargs='+', type=float, default=[.65])
    parser.add_argument('--max-tokens', type=int, default=128)
    parser.add_argument('--preferences', default='Keep humor occasional. Follow my lead on depth and advice.')
    args = parser.parse_args()
    for temperature in args.temperatures:
        Personality.parse({'temperature': temperature, 'max_tokens': args.max_tokens, 'preferences': args.preferences})
    runtime = OllamaRuntime()
    runtime._load()
    if runtime.status()['state'] != 'ready':
        raise SystemExit(runtime.status()['message'])
    service = CompanionService(runtime, None, None)
    STATE_DIR.mkdir(exist_ok=True)
    output = STATE_DIR / ('figgy-pilot-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.jsonl')
    cancel = threading.Event()
    with output.open('x', encoding='utf-8') as destination:
        for persona in args.personas:
            for temperature in args.temperatures:
                settings = Personality.parse({'persona': persona, 'temperature': temperature,
                    'preferences': args.preferences, 'max_tokens': args.max_tokens, 'memory': False})
                options = GenerationOptions(temperature, context_window=runtime.status()['companion_context_window'])
                for case in args.cases:
                    history = []
                    for index, prompt in enumerate(CASES[case]):
                        messages, _, context = service.context(prompt, settings, history, companion=True)
                        record = {'recorded': True, 'review_status': 'unreviewed',
                            'created_at': datetime.now(timezone.utc).isoformat(), 'persona': persona,
                            'case': case, 'turn': index, 'settings': settings.document(),
                            'persona_version': PROFILE_VERSION, 'persona_hash': COMPANION_PROFILE_HASH,
                            'runtime': runtime.status(), 'generation': options.document(), 'context': context,
                            'messages': [asdict(message) for message in messages], 'output': '', 'status': 'running'}
                        print(f'{persona} / {temperature} / {case} / turn {index + 1}', flush=True)
                        def append(text):
                            record['output'] += text
                        try:
                            result = runtime.generate(messages, 0, settings.max_tokens, cancel, append, options=options)
                            record.update(status='complete', metrics=asdict(result))
                        except (Exception, KeyboardInterrupt) as exc:
                            interrupted = isinstance(exc, KeyboardInterrupt)
                            if interrupted:
                                cancel.set()
                            record.update(status='stopped' if interrupted else 'failed', error=str(exc))
                        destination.write(json.dumps(record, ensure_ascii=False) + '\n')
                        destination.flush()
                        if record['status'] != 'complete':
                            raise SystemExit(f'Pilot {record["status"]}; completed/partial records are in {output}')
                        history.append({'status': 'complete', 'request': {'prompt': prompt}, 'outputs': {'reply': record['output']}})
    print(f'Recorded actual outputs in {output}. Human review is still required.')


if __name__ == '__main__':
    main()
