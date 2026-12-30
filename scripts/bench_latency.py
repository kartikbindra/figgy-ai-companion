"""Time the stages of a spoken turn on this machine: Whisper, the local model and Kokoro.

Start Ollama first, then run: python scripts/bench_latency.py [--model figgy-2b] [--messages 20]
The clips are synthetic speech, so they time Whisper but say nothing about real-microphone accuracy.
"""
import argparse
import hashlib
from importlib import import_module
import json
import math
import os
from pathlib import Path
import platform
import re
import sys
import threading
import time
from urllib.request import urlopen
import wave


ROOT = Path(__file__).resolve().parents[1]
CLIPS = ROOT / '.artifacts' / 'latency'
STAGES = ('stt', 'model', 'tts')
PERSONA = 'dark_comedian'  # Speaks the test clips, so they stay the same from run to run.
VOICE = 'bm_puck_fable'  # The app's default voice.
CLIP_RATE = 16000
WARM_UP = 'Morning. Nothing much is happening yet.'
MESSAGES = (
    'I just made my third coffee of the day.',
    'My laptop fan sounds like it wants to leave.',
    'I am going to start running tomorrow morning.',
    'I burnt the toast again.',
    'The bus was twenty minutes late today.',
    'I bought another notebook that I will never use.',
    'My plant has one leaf left.',
    'I stayed up until three watching videos about bridges.',
    'I finally cleaned my desk.',
    'It is raining and I have no umbrella.',
    'I think I will learn to cook this weekend.',
    'My phone is at four percent.',
    'I have nine tabs open about how to focus.',
    'My neighbour is drilling on a Sunday.',
    'I replied to an email from last month.',
    'I ate cereal for dinner.',
    'The lift is broken and I live on the sixth floor.',
    'I have been putting off my laundry all week.',
    'I joined a meeting five minutes early by mistake.',
    'My socks do not match today.',
)
ROWS = (
    ('silence_wait', 'Silence wait (setting)'),
    ('stt', 'Speech to text'),
    ('model_first_token', 'Model first token'),
    ('model_first_sentence', 'Model, first sentence'),
    ('model_total', 'Model, full reply'),
    ('attempts', 'Model attempts (count)'),
    ('tts', 'Speech, whole reply'),
    ('tts_first_sentence', 'Speech, first sentence'),
    ('total', 'Estimated total, whole reply spoken'),
    ('total_first_sentence', 'Estimated total, first sentence spoken'),
)


def percentile(values, share):
    """Linear interpolation between the two closest ranks."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * share
    low = math.floor(position)
    high = math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summarize(rows):
    summary = {}
    for key, _label in ROWS:
        values = [row[key] for row in rows if row.get(key) is not None]
        if values:
            summary[key] = {'median': round(percentile(values, .5), 3), 'p90': round(percentile(values, .9), 3),
                            'samples': len(values)}
    return summary


def add_totals(row, silence, stages):
    """Sum the stages of one message, only when every stage was measured for it."""
    if set(stages) == set(STAGES) and all(row.get(key) is not None for key in ('stt', 'model_total')):
        for total, model, speech in (('total', 'model_total', 'tts'),
                                     ('total_first_sentence', 'model_first_sentence', 'tts_first_sentence')):
            if row.get(model) is not None and row.get(speech) is not None:
                row[total] = round(silence + row['stt'] + row[model] + row[speech], 3)
    return row


def first_sentence(text):
    """The first piece the app speaks, by the main rules of renderer/sentences.js."""
    text = text.strip()
    for found in re.finditer(r'[.!?]+["\'”’)\]]*(?=\s)|\n\s*\n', text):
        piece = text[:found.end()].strip()
        if len(piece) >= 12 and not found[0].startswith('..') and not re.match(r'\s*[a-z]', text[found.end():]):
            return piece
    return text


def silence_setting(repo):
    source = (repo / 'apps' / 'figgy-desktop' / 'renderer' / 'microphone.js').read_text(encoding='utf-8')
    found = re.search(r'speechEnd\s*=\s*Math\.ceil\(\s*([0-9.]+)\s*/', source)
    return float(found[1]) if found else None


def words(text):
    return re.findall(r"[a-z0-9']+", text.lower().replace('’', "'"))


def timed(function, *args):
    started = time.perf_counter()
    result = function(*args)
    return result, round(time.perf_counter() - started, 3)


def to_clip(wav):
    """Resample Kokoro's 24 kHz audio to the microphone's 16 kHz, with a short quiet lead and tail."""
    import io
    import numpy as np

    with wave.open(io.BytesIO(wav), 'rb') as source:
        samples = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2').astype(np.float64)
    doubled = np.zeros(len(samples) * 2)
    doubled[::2] = samples * 2
    taps = np.arange(-48, 49)
    low_pass = np.sinc(taps / 3) / 3 * np.hamming(len(taps))
    resampled = np.convolve(doubled, low_pass, 'same')[::3]
    padded = np.concatenate((np.zeros(int(.28 * CLIP_RATE)), resampled, np.zeros(int(.5 * CLIP_RATE))))
    return np.clip(padded, -32768, 32767).astype('<i2').tobytes()


def clip(kokoro, text):
    path = CLIPS / (hashlib.sha256(text.encode()).hexdigest()[:16] + '.wav')
    if not path.is_file():
        CLIPS.mkdir(parents=True, exist_ok=True)
        frames = to_clip(kokoro.synthesize({'text': text, 'persona': PERSONA}))
        with wave.open(str(path), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(CLIP_RATE)
            output.writeframes(frames)
    with wave.open(str(path), 'rb') as source:
        return source.readframes(source.getnframes())


class Model:
    """The same build, answer and warm-up path the desktop uses, with each generate call observed."""

    def __init__(self, name):
        if name:
            os.environ['FIGGY_COMIC_MODEL'] = name
        self.qwen = import_module('services.comic.qwen')
        self.work = import_module('services.inference.work')
        self.runtime = self.qwen.runtime()
        self.runtime.check_model()
        self.calls = []
        self.turns = []
        generate = self.runtime.generate

        def observed(*args, **kwargs):
            started = time.perf_counter()
            result = generate(*args, **kwargs)
            self.calls.append((started, result))
            return result
        self.runtime.generate = observed

    def options(self):
        return self.work.GenerationOptions(self.qwen.TEMPERATURE, context_window=self.runtime.companion_context)

    def load(self):
        messages, _ = self.qwen.build(self.runtime, 'Hello.', [], (), tools=True)
        self.runtime.generate(messages, 0, 1, threading.Event(), lambda _text: None, options=self.options(),
                              tools=self.qwen.worded(self.qwen.TOOLS))

    def placement(self):
        """Ask Ollama how much of the model sits in video memory."""
        try:
            with urlopen(self.runtime.host + '/api/ps', timeout=5) as response:
                for model in json.load(response)['models']:
                    if model.get('name') == self.runtime.profile['model'] and model.get('size'):
                        return f'{round(100 * model.get("size_vram", 0) / model["size"])}% in video memory'
        except (OSError, ValueError, KeyError):
            pass
        return 'unknown'

    def answer(self, text):
        """Reply to one message inside a growing conversation, as the app would."""
        self.calls = []
        started = time.perf_counter()
        emitted = []
        reply, calls, _result, context = self.qwen.answer(
            self.runtime, text, self.turns, [], threading.Event(), lambda _text: emitted.append(time.perf_counter()), tools=True,
            options=self.options())
        total = round(time.perf_counter() - started, 3)
        began, first = self.calls[0]
        token = first.first_token_seconds
        self.turns.append({'id': str(len(self.turns)), 'status': 'complete', 'request': {'prompt': text},
                           'outputs': {'reply': reply}, **({'tool': calls[0]} if calls else {})})
        return reply, {'model_first_token': None if token is None else round(began - started + token, 3),
                       'model_first_sentence': round(emitted[0] - started, 3) if emitted else None,
                       'model_total': total, 'attempts': context.get('attempts') or len(self.calls),
                       'tool_call': bool(calls)}


def run(args, log):
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo))
    stages = args.stages
    count = min(args.messages, len(MESSAGES))
    silence = args.silence if args.silence is not None else silence_setting(repo)
    if silence is None:
        raise SystemExit('Could not read the silence wait from microphone.js. Pass --silence.')
    report = {'code': str(repo), 'machine': {'system': platform.platform(), 'processor': platform.processor(),
              'python': platform.python_version()}, 'stages': list(stages), 'messages': count,
              'silence_seconds': silence, 'load': {}, 'first_call': {}}
    kokoro = whisper = model = None

    if 'model' in stages:
        model = Model(args.model)
        report['model'] = model.runtime.profile['model']
        _, report['load']['model'] = timed(model.load)
        report['placement'] = model.placement()
        log({'event': 'loaded', 'stage': 'model', 'seconds': report['load']['model'], 'placement': report['placement']})
        _, report['first_call']['model'] = timed(model.answer, WARM_UP)
        log({'event': 'first_call', 'stage': 'model', 'seconds': report['first_call']['model']})

    if 'tts' in stages or 'stt' in stages:
        kokoro = import_module('services.providers.kokoro_speech')
        _, loading = timed(kokoro.load_pipeline, 'a')
        _, first = timed(kokoro.synthesize, {'text': WARM_UP, 'persona': VOICE})
        if 'tts' in stages:
            report['load']['tts'], report['first_call']['tts'] = loading, first

    clips = []
    if 'stt' in stages:
        clips = [clip(kokoro, text) for text in MESSAGES[:count]]
        whisper = import_module('services.providers.whisper_speech')
        loaded, report['load']['stt'] = timed(whisper.load_model)
        if loaded is None:
            raise SystemExit(f'Whisper {whisper.MODEL} is not downloaded. Leave stt out of --stages.')
        report['whisper'] = f'{whisper.MODEL} on {getattr(getattr(loaded, "model", None), "device", "unknown")}'
        _, report['first_call']['stt'] = timed(whisper.transcribe, clip(kokoro, WARM_UP))

    rows, exact = [], 0
    for index, text in enumerate(MESSAGES[:count]):
        row = {'event': 'message', 'index': index, 'silence_wait': silence}
        reply = text
        try:
            if whisper:
                heard, row['stt'] = timed(whisper.transcribe, clips[index])
                row['heard_exactly'] = words(heard) == words(text)
                exact += row['heard_exactly']
            if model:
                reply, measured = model.answer(text)
                row.update(measured, reply_characters=len(reply))
            # A tool request is not spoken as it stands, so it has no speech time.
            if 'tts' in stages and reply.strip() and not row.get('tool_call'):
                _, row['tts'] = timed(kokoro.synthesize, {'text': reply, 'persona': VOICE})
                _, row['tts_first_sentence'] = timed(
                    kokoro.synthesize, {'text': first_sentence(reply), 'persona': VOICE})
        except Exception as error:  # Keep the rows already measured, and report the failure.
            row['error'] = f'{type(error).__name__}: {error}'[:300]
        rows.append(add_totals(row, silence, stages))
        log(row)

    report['failed'] = sum('error' in row for row in rows)
    report['tool_calls'] = sum(bool(row.get('tool_call')) for row in rows)
    if whisper:
        report['clips_heard_exactly'] = exact
    report['summary'] = summarize([row for row in rows if 'error' not in row])
    return report


def table(report):
    lines = [f'Code: {report["code"]}']
    if 'model' in report:
        lines.append(f'Model: {report["model"]} ({report["placement"]})')
    if 'whisper' in report:
        lines.append(f'Speech to text: {report["whisper"]}')
    for name, key in (('Load, not in the percentiles', 'load'), ('First call, not in the percentiles', 'first_call')):
        if report[key]:
            lines.append(f'{name}: ' + ', '.join(f'{stage} {seconds:.2f} s' for stage, seconds in report[key].items()))
    lines.append(f'{"Stage":<40}{"median":>9}{"p90":>9}{"n":>5}')
    for key, label in ROWS:
        if key in report['summary']:
            found = report['summary'][key]
            lines.append(f'{label:<40}{found["median"]:>9.2f}{found["p90"]:>9.2f}{found["samples"]:>5}')
    lines.append(f'Failed messages: {report["failed"]}. Tool calls: {report["tool_calls"]}.'
                 + (f' Clips transcribed word for word: {report["clips_heard_exactly"]} of {report["messages"]}.'
                    if 'clips_heard_exactly' in report else ''))
    return '\n'.join(lines)


def stage_list(value):
    found = tuple(item.strip() for item in value.split(',') if item.strip())
    if not found or set(found) - set(STAGES):
        raise argparse.ArgumentTypeError('Choose from stt, model and tts.')
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--model', help='Ollama model name; the default is the one the app would use')
    parser.add_argument('--messages', type=int, default=5, help=f'how many of the {len(MESSAGES)} messages to time')
    parser.add_argument('--stages', type=stage_list, default=STAGES)
    parser.add_argument('--silence', type=float, help='silence wait in seconds; the default is read from microphone.js')
    parser.add_argument('--repo', type=Path, default=ROOT, help='checkout whose code is timed')
    parser.add_argument('--log', type=Path, help='append each result to this file as one JSON line')
    parser.add_argument('--json', action='store_true', help='print the report as JSON')
    args = parser.parse_args()
    if args.messages < 1:
        parser.error('Time at least one message.')
    # As in the desktop server. Offline mode makes a missing model fail instead of downloading.
    os.environ.setdefault('OMP_NUM_THREADS', '4')
    os.environ.setdefault('MKL_NUM_THREADS', '4')
    os.environ.setdefault('HF_HUB_OFFLINE', '1')

    def log(row):
        if args.log:
            with args.log.open('a', encoding='utf-8') as output:
                output.write(json.dumps(row) + '\n')

    report = run(args, log)
    log({'event': 'report', **report})
    print(json.dumps(report, indent=2) if args.json else table(report))


if __name__ == '__main__':
    main()
