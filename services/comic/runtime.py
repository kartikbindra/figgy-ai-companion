"""One private llama.cpp process. Changing the adapter resets its KV cache."""
from dataclasses import asdict
import json
import os
import re
import secrets
import socket
import subprocess
import time
from urllib.request import build_opener, ProxyHandler, Request

from services.inference.runtime import GenerationResult
from services.inference.work import Message
from . import BASE, HOME
from .export import manifest, QUANT, SHA
from .model import digest, folder_for
from .qwen import CHOICE as QWEN3, LABEL as QWEN3_LABEL

SERVER = HOME / 'llama' / ('llama-server.exe' if os.name == 'nt' else 'llama-server')


def status_reply(text):
    """The free-text channel receives no authoritative desktop receipts."""
    question = text.strip().lower()
    if not re.match(r"^(?:did|have|has|was|were|is|are|can you confirm|could you confirm)\b", question):
        return None
    if re.search(r"\b(?:possible|how to|a way to|trying to|able to|supposed to)\b", question):
        return None
    if re.search(r'\bcalendar\b', question) and re.search(r'\b(add|put|book|schedule|save)\w*\b', question):
        return "I can't edit your calendar. Please check the calendar app."
    if (re.search(r'\b(message|email|mail|text)\b|\b(?:send|sent|deliver|delivered) it\b', question)
            and re.search(r'\b(sent|send|deliver(?:ed)?|go through)\b', question)):
        return "I can't verify delivery here. Check the outgoing message in the app you used."
    if re.search(r'\b(timer|reminder|alarm|pomodoro)\b', question) and re.search(
            r'\b(set|start|started|running|saved|active|scheduled)\b', question):
        return "I can't verify that from chat. Please check the timer or reminders panel."
    return None


def direct_reply(text):
    """Bounded replies for standalone requests where a roast would do harm."""
    receipt = status_reply(text)
    if receipt:
        return 'unverified_tool_status', receipt
    normalized = ' '.join(text.lower().replace('’', "'").split()).strip(' .!?')
    if re.fullmatch(
            r"(?:please[ ,]+)?(?:stop (?:teasing|roasting|mocking)(?: me)?|(?:stop|no more|enough(?: with)?) "
            r"(?:the )?(?:jokes|sarcasm|banter)|no jokes(?: please)?|i'm done with (?:the )?jokes)"
            r"(?:[,.! ]+(?:please|i'm serious|answer plainly(?: from now on)?))?", normalized):
        return 'tone_request', "Got it. I'll stop teasing."
    if ('?' not in text and len(normalized) < 160
            and re.search(r"\b(?:i feel (?:really |so )?(?:awful|miserable|alone|devastated)|i can't stop crying|"
                          r"my (?:dog|cat|friend|dad|mom|mum|brother|sister) (?:died|passed away))\b", normalized)
            and not re.search(r"\b(?:help|write|tell me|explain|how|what should|can you|could you)\b", normalized)):
        return 'support', "I'm sorry you're hurting. Do you want to talk about it?"
    return None


def chat_messages(messages):
    # Short, fictional demonstrations make the conversational format concrete.
    samples = [
        Message('user', 'I slept through seven alarms.'),
        Message('assistant', 'At eight it becomes a podcast.'),
        Message('user', 'I spent an hour picking a font for an empty document.'),
        Message('assistant', 'What a gorgeous way to say fuck all.'),
        Message('user', 'I got rejected and it actually hurts.'),
        Message('assistant', 'That hurts when you had your hopes up. Want to tell me about it?'),
    ]
    if messages[0].role != 'system':
        return [asdict(m) for m in messages]
    system = Message('system', messages[0].content + '\nThe first three exchanges are fictional style examples. '
                     'Keep casual replies to one line. Skip the follow-up question unless needed.')
    return [asdict(m) for m in [system, *samples, *messages[1:]]]


def choices():
    items = {QWEN3: QWEN3_LABEL, 'default': 'GPT Luna · cloud'}
    if SERVER.is_file() and QUANT.is_file():
        items['base'] = 'Qwen 2B · abliterated base'
        for path in sorted((HOME / 'adapters').glob('*/desktop.enabled')):
            name = path.parent.name
            if name not in ('base', 'default') and (path.parent / 'adapter.gguf').is_file():
                items[name] = 'Qwen 2B + ' + name + ' (experimental)'
    return items


class ComicRuntime:
    companion_context = 6144

    def __init__(self, name):
        self.name = name
        self.process = None
        self.client = build_opener(ProxyHandler({}))

    def close(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = None

    def open(self, route, data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = Request(self.url + route, body, {'Content-Type': 'application/json',
                                                  'Authorization': 'Bearer ' + self.secret})
        try:
            return self.client.open(request, timeout=120)
        except OSError as err:
            raise RuntimeError('Local Qwen request failed. Check .artifacts/comic/server.log') from err

    def check_model(self):
        if self.process and self.process.poll() is None:
            return self.profile
        if not SERVER.is_file() or not QUANT.is_file() or digest(QUANT) != SHA:
            raise ValueError('Install the pinned Qwen GGUF and llama-server. See docs/DARK_COMEDIAN.md')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.url = f'http://127.0.0.1:{port}'
        self.secret = secrets.token_hex(32)
        args = [str(SERVER), '-m', str(QUANT), '--host', '127.0.0.1', '--port', str(port),
                '-c', str(self.companion_context), '-np', '1', '-t', '6', '--reasoning', 'off',
                '--no-webui', '--log-verbosity', '2', '--api-key', self.secret]
        revision = SHA
        if self.name != 'base':
            path = folder_for(self.name) / 'adapter.gguf'
            meta = manifest(self.name)
            if meta['quant'] != SHA or digest(path) != meta['gguf']:
                raise ValueError('Invalid comic adapter or parent')
            args += ['--lora', str(path)]
            revision += '+' + meta['gguf']
        self.profile = {'model': BASE + ':' + self.name, 'digest': revision}
        with (HOME / 'server.log').open('wb') as log:
            self.process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for _ in range(240):
            if self.process.poll() is not None:
                break
            try:
                with self.open('/health') as response:
                    if json.load(response)['status'] == 'ok':
                        return self.profile
            except RuntimeError:
                time.sleep(.2)
        self.close()
        raise RuntimeError('Qwen startup failed. Check .artifacts/comic/server.log')

    def status(self):
        return {'companion_input_budget': self.companion_context - 768,
                'companion_context_window': self.companion_context}

    def count_tokens(self, messages):
        self.check_model()
        with self.open('/apply-template', {'messages': chat_messages(messages),
                                           'chat_template_kwargs': {'enable_thinking': False}}) as r:
            prompt = json.load(r)['prompt']
        with self.open('/tokenize', {'content': prompt, 'parse_special': True}) as r:
            return len(json.load(r)['tokens'])

    def generate(self, messages, strength, max_tokens, cancel, on_text, *, options):
        self.check_model()
        started = time.monotonic()
        payload = dict(messages=chat_messages(messages), temperature=options.temperature,
                       top_p=options.top_p, max_tokens=max_tokens, stream=True, seed=41, repeat_penalty=1.04,
                       chat_template_kwargs={'enable_thinking': False}, stream_options={'include_usage': True})
        reason, first, usage = None, None, {}
        with self.open('/v1/chat/completions', payload) as response:
            for line in response:
                if cancel.is_set():
                    reason = 'stopped'
                    break
                if not line.startswith(b'data: ') or line.strip() == b'data: [DONE]':
                    continue
                chunk = json.loads(line[6:])
                usage = chunk.get('usage') or usage
                for choice in chunk.get('choices', []):
                    text = choice['delta'].get('content')
                    if text:
                        first = first or time.monotonic() - started
                        on_text(text)
                    reason = choice.get('finish_reason') or reason
        if not reason:
            raise RuntimeError('Incomplete local Qwen response')
        return GenerationResult(usage.get('completion_tokens', 0), time.monotonic() - started, reason,
                                first_token_seconds=first, prompt_tokens=usage.get('prompt_tokens'))
