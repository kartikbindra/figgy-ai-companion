"""Optional local Ollama provider. Activation hooks are intentionally unsupported."""
import hashlib
import copy
from contextlib import contextmanager
import ctypes
from http.client import HTTPConnection, HTTPException
import json
import os
import socket
import threading
import time
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, Request, build_opener
from urllib.error import HTTPError

from services.inference.runtime import GenerationResult
from services.inference.work import GenerationOptions, Message


DEFAULT_MODEL = 'huihui_ai/qwen3-abliterated'
DEVICES = ('auto', 'gpu', 'cpu')


def device_setting():
    """FIGGY_DEVICE: where the local speech and chat models may run."""
    chosen = os.environ.get('FIGGY_DEVICE', 'auto').strip().lower()
    if chosen not in DEVICES:
        raise ValueError(f'FIGGY_DEVICE must be one of {", ".join(DEVICES)}.')
    return chosen


class OllamaModelError(RuntimeError):
    pass


# On top of the model's own size: its working memory, and a little for everything else.
GPU_SPARE = 10 ** 9


def free_memory():
    """Bytes that Windows can still promise to programs, page file included. None on other systems.

    Loading onto the graphics card needs room for the whole model here, even for the layers that end up in video memory.
    """
    if os.name != 'nt':
        return None

    class Status(ctypes.Structure):
        _fields_ = [('size', ctypes.c_ulong), ('load', ctypes.c_ulong),
                    *((name, ctypes.c_ulonglong) for name in ('total', 'free', 'total_promise', 'free_promise',
                                                              'total_virtual', 'free_virtual', 'extended'))]

    status = Status(size=ctypes.sizeof(Status))
    return status.free_promise if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None


class _Handler(HTTPHandler):
    """Remember each request's connection so that a cancelled request can be cut off."""

    def http_open(self, request):
        def connect(*args, **kwargs):
            request.connection = HTTPConnection(*args, **kwargs)
            return request.connection
        return self.do_open(connect, request)


_opener = build_opener(_Handler)


def urlopen(request, timeout):
    return _opener.open(request, timeout=timeout)


@contextmanager
def cut_off_when(cancel, request):
    """Ollama is silent until it has read the whole prompt, which can take a minute on a CPU.

    Closing the connection ends that wait at once and makes Ollama stop working on it.
    """
    finished = threading.Event()

    def watch():
        while not finished.wait(.1):
            sock = getattr(getattr(request, 'connection', None), 'sock', None)
            if cancel.is_set() and sock:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # it had already closed

    threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        finished.set()


def gpu_load_failure(message):
    text = message.lower()
    return 'cuda' in text and any(marker in text for marker in (
        'shared object initialization failed', 'llama-server process has terminated', 'llama runner process has terminated',
        'out of memory', 'unable to allocate', 'failed to allocate'))


class OllamaRuntime:
    def __init__(self, *, model=None, cpu_only=False, keep_alive='15m', gpu_layers=None):
        self.host = os.environ.get('OLLAMA_HOST', 'http://127.0.0.1:11434').rstrip('/')
        parsed = urlsplit(self.host)
        if parsed.scheme != 'http' or parsed.hostname not in ('localhost', '127.0.0.1') or parsed.username or parsed.password or parsed.path:
            raise ValueError('OLLAMA_HOST must be a local HTTP origin.')
        self.model = model if model is not None else os.environ.get('LLM_MODEL', DEFAULT_MODEL)
        self.cpu_only = cpu_only
        self.gpu_layers = gpu_layers  # None leaves the split between video and system memory to Ollama.
        self.keep_alive = keep_alive
        self.used = False  # A reply or warm-up has left the model loaded.
        self.model_lock = threading.RLock()
        self.lock = threading.RLock()
        self.state, self.message = 'not_loaded', 'Connect to the configured local Ollama model in Local setup.'
        self.profile = None
        self.load_thread = None
        self.companion_context = int(os.environ.get('FIGGY_CONTEXT_TOKENS', '8192'))
        GenerationOptions(context_window=self.companion_context)  # Validate before admission.
        self.cpu_recovery = False
        self.model_bytes = 0
        self.load_seconds = None

    def gpu_share(self):
        """Fraction of the loaded model in video memory, or None when it is not loaded."""
        try:
            with urlopen(Request(self.host + '/api/ps'), timeout=1) as response:
                loaded = json.load(response)['models']
            name = self.model if ':' in self.model else self.model + ':latest'
            found = next(m for m in loaded if m.get('name') in (self.model, name))
            return found['size_vram'] / found['size']
        except (OSError, HTTPException, ValueError, KeyError, TypeError, ZeroDivisionError, StopIteration):
            return None

    def short_of_memory(self):
        free = free_memory()
        return free is not None and free < self.model_bytes + GPU_SPARE

    def retry_gpu(self, load):
        """Leave CPU recovery and run `load`, which makes one request. Return whether the model is off the CPU again."""
        with self.model_lock:
            self.unload()  # Otherwise Ollama may keep using the copy that is on the CPU.
            self.cpu_recovery = False
            try:
                load()  # A second failure brings CPU recovery back by itself.
            except Exception:
                self.cpu_recovery = True
                raise
            return not self.cpu_recovery

    def execution_mode(self):
        if self.cpu_only:
            return 'Ollama CPU'
        if self.cpu_recovery:
            return 'CPU recovery'
        share = self.gpu_share()
        if share is None:
            return 'Ollama automatic'
        if share >= .999:
            return 'Ollama GPU'
        return f'Ollama GPU + CPU ({share:.0%} in video memory)' if share > 0 else 'Ollama CPU'

    def unload(self):
        """Free the model's memory now instead of waiting for keep_alive to pass."""
        if not self.used:
            return
        body = json.dumps({'model': (self.profile or {}).get('model', self.model), 'keep_alive': 0}).encode()
        try:
            with urlopen(Request(self.host + '/api/generate', body, {'Content-Type': 'application/json'}), timeout=2) as response:
                response.read()
            self.used = False
        except (OSError, HTTPException):
            pass  # keep_alive still frees it later

    def status(self):
        mode = self.execution_mode()  # asks Ollama, so keep it outside the lock
        with self.lock:
            return {'state': self.state, 'message': self.message, 'provider': 'ollama',
                    'model_id': self.model, 'model_revision': (self.profile or {}).get('digest', 'not verified'),
                    'profile': copy.deepcopy(self.profile), 'dependencies_available': True,
                    'load_seconds': self.load_seconds, 'strength_cap': 0, 'max_input_tokens': 2048, 'max_output_tokens': 256,
                    'companion_input_budget': self.companion_context - 256,
                    'companion_max_output_tokens': 4096,
                    'execution_mode': mode,
                    'companion_context_window': self.companion_context,
                    'input_budget_unit': 'conservative UTF-8 bytes plus message overhead',
                    'evidence': 'Different checkpoint/runtime; prompt-only experiments', 'local_only': True,
                    'capabilities': {'activation': False, 'structured_messages': True}}

    def _state(self, state, message):
        with self.lock:
            self.state, self.message = state, message

    def load_async(self, device=None):
        if device is not None:
            raise ValueError('Ollama manages its own device; choose automatic setup.')
        with self.lock:
            if self.state in ('loading', 'ready'):
                return
            self._state('loading', 'Checking the installed Ollama model…')
            self.load_thread = threading.Thread(target=self._load, daemon=True)
            self.load_thread.start()

    def _load(self):
        started = time.monotonic()
        try:
            self.check_model()
            self._state('loading', 'Warming the installed model before your first message…')
            # Materialize weights now rather than advertising readiness after a tags probe.
            # This is a tiny real generation, with no conversation or memory writes.
            from services.personality.compose import COMPANION_PERSONA, Personality
            settings = Personality(persona=COMPANION_PERSONA)
            system, _ = settings.render('Hello.', companion=True)
            self.generate((Message('system', system), Message('user', 'Hello.')), 0, 1, threading.Event(), lambda text: None,
                          options=GenerationOptions(context_window=self.companion_context))
            self.load_seconds = round(time.monotonic() - started, 3)
            self._state('ready', 'Local model warmed and ready.' + (' CPU recovery is active.' if self.cpu_recovery else ''))
        except Exception as exc:
            self.load_seconds = round(time.monotonic() - started, 3)
            self._state('error', f'Ollama connection failed: {str(exc)[:300]}')

    def check_model(self):
        """Identify the installed model before generation without loading its weights."""
        with urlopen(self.host + '/api/tags', timeout=5) as response:
            models = json.load(response)['models']
        configured = self.model if ':' in self.model else self.model + ':latest'
        model = next((m for m in models if m.get('name') in (self.model, configured)), None)
        if not model or not model.get('digest'):
            raise ValueError(f'Configured model {self.model} is not installed. Pull it explicitly with Ollama first.')
        native_context = model.get('details', {}).get('context_length')
        with self.lock:
            self.model_bytes = model.get('size') or 0
            if type(native_context) is int and native_context >= 2048:
                self.companion_context = min(self.companion_context, native_context)
            profile = {'provider': 'ollama', 'model': model['name'], 'digest': model['digest'],
                       'details': model.get('details', {}), 'thinking': False,
                       'context': 2048, 'companion_context': self.companion_context,
                       'token_budget': 'conservative UTF-8 byte estimate; reserve output allowance plus 256 template tokens',
                       'decoding': 'per-job; experiments greedy'}
            profile['hash'] = hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()
            self.profile = profile
        return profile

    def count_tokens(self, messages):
        # Ollama has no tokenizer endpoint here. Reserve generously and label the estimate.
        return sum(len(m.content.encode('utf-8')) + 32 for m in messages) + 32

    def generate(self, messages, strength, max_tokens, cancel, on_text, recipe_id=None, *, options=None,
                 tools=None, on_tool=None, sampling=None, input_tokens=None):
        """`input_tokens` is the caller's own estimate, tools included, for when counting bytes is too strict."""
        if strength:
            raise ValueError('Ollama does not support this activation recipe.')
        if cancel.is_set():
            return GenerationResult(0, 0, 'stopped')
        if isinstance(messages, str):
            payload_messages = [{'role': 'user', 'content': messages}]
        else:
            payload_messages = [{'role': m.role, 'content': m.content,
                                 **({'tool_calls': list(m.tool_calls)} if getattr(m, 'tool_calls', ()) else {}),
                                 **({'tool_name': m.tool_name} if getattr(m, 'tool_name', '') else {})} for m in messages]
        options = options or GenerationOptions()
        context_window = options.context_window or 2048
        companion = options.context_window is not None
        budget = context_window - max_tokens - 256 if companion else 2048
        structured = [Message(m['role'], m['content']) for m in payload_messages]
        if (self.count_tokens(structured) if input_tokens is None else input_tokens) > budget:
            raise ValueError('Messages exceed the configured conservative input budget.')
        started = time.monotonic()
        decoding = {'temperature': options.temperature, 'num_predict': max_tokens, 'num_ctx': context_window}
        on_cpu = {'num_gpu': 0, 'num_batch': 64, 'use_mmap': True}
        if self.cpu_only:
            decoding.update(on_cpu)
        elif companion and self.gpu_layers is not None:
            decoding['num_gpu'] = self.gpu_layers
        if options.temperature:
            decoding.update(top_p=options.top_p, top_k=0, seed=-1)
        else:
            decoding['seed'] = 0
        payload = {'model': self.profile['model'], 'messages': payload_messages, 'stream': True,
                   'think': False, 'keep_alive': self.keep_alive if companion else 0,
                   'options': decoding}
        if tools:
            payload['tools'] = tools
        decoding.update(sampling or {})
        count, reason, complete = 0, 'end', False
        emitted = False
        recovery = None
        first_token_seconds = None
        timing = {}
        with self.model_lock:
            for attempt in range(3):
                if cancel.is_set():
                    break
                if companion and self.cpu_recovery:
                    decoding.update(on_cpu)
                    recovery = 'GPU loading failed; this reply used CPU recovery with the same model.'
                self.used = self.used or companion
                req = Request(self.host + '/api/chat', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
                try:
                    try:
                        with cut_off_when(cancel, req):
                            response = urlopen(req, timeout=180)
                    except HTTPError as exc:
                        detail = exc.read(4096).decode('utf-8', errors='replace')
                        try:
                            detail = json.loads(detail).get('error', detail)
                        except (ValueError, AttributeError):
                            pass
                        raise OllamaModelError(f'Ollama model error ({exc.code}): {str(detail)[:1800]}') from exc
                    with response:
                        for line in response:
                            if cancel.is_set():
                                reason = 'stopped'
                                break
                            chunk = json.loads(line)
                            if chunk.get('error'):
                                raise OllamaModelError(str(chunk['error']))
                            text = chunk.get('message', {}).get('content', '')
                            if text:
                                if first_token_seconds is None:
                                    first_token_seconds = round(time.monotonic() - started, 3)
                                emitted = True
                                on_text(text)
                            for call in chunk.get('message', {}).get('tool_calls') or ():
                                if on_tool:
                                    emitted = True
                                    on_tool(call.get('function') or {})
                            if chunk.get('done'):
                                timing = chunk
                                complete = True
                                count = chunk.get('eval_count', 0)
                                reason = chunk.get('done_reason', 'end')
                                break
                    break
                except (OSError, HTTPException):
                    if not cancel.is_set():
                        raise
                    reason = 'stopped'
                    break
                except OllamaModelError as exc:
                    # Retry only a known GPU load failure before any output. Never
                    # duplicate partial text or silently change an experiment backend.
                    if companion and not self.cpu_only and not self.cpu_recovery and not emitted and not cancel.is_set() and gpu_load_failure(str(exc)):
                        if 'num_gpu' in decoding:
                            # The chosen layer count did not fit this time. Let Ollama choose before giving up on the GPU.
                            self.gpu_layers = None
                            del decoding['num_gpu']
                            continue
                        with self.lock:
                            self.cpu_recovery = True
                            self.message = 'GPU loading failed; companion chat is using CPU recovery with the same model.'
                        continue
                    raise
        if not complete and not cancel.is_set():
            raise RuntimeError('Ollama stream ended without a completion record; partial output was preserved.')
        eval_seconds = timing.get('eval_duration', 0) / 1e9
        return GenerationResult(count, round(time.monotonic() - started, 3), 'stopped' if cancel.is_set() else reason, recovery,
            first_token_seconds, round(timing.get('load_duration', 0) / 1e9, 3), timing.get('prompt_eval_count'),
            round(timing.get('prompt_eval_duration', 0) / 1e9, 3), round(count / eval_seconds, 2) if eval_seconds > 0 else None)
