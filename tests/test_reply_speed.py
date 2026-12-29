"""GPU choice, the reply length cap and the retry time budget."""
import io
import json
import re
import threading
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest

from scripts.figgy_desktop import Desktop
from services.comic import qwen
from services.inference.runtime import GenerationResult
from services.inference.work import GenerationOptions
from services.providers import whisper_speech
from services.providers.ollama import OllamaRuntime

CHAT = GenerationOptions(.8, context_window=6144)


@pytest.fixture(autouse=True)
def plain_voice(monkeypatch):
    # The reply loop is the same for every voice. The deadpan one asks the model nothing before it answers.
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'deadpan')


def sent(monkeypatch, device, *responses):
    if device is None:
        monkeypatch.delenv('FIGGY_DEVICE', raising=False)
    else:
        monkeypatch.setenv('FIGGY_DEVICE', device)
    runtime = qwen.runtime()
    runtime.profile = {'model': 'test-only'}
    done = json.dumps({'message': {'content': 'Yes.'}, 'done': True, 'eval_count': 1, 'done_reason': 'stop'}).encode()
    with patch('services.providers.ollama.urlopen', side_effect=[*responses, io.BytesIO(done)]) as call:
        runtime.generate('Hello.', 0, 80, threading.Event(), lambda _text: None, options=CHAT)
    return runtime, [json.loads(item.args[0].data) for item in call.call_args_list]


@pytest.mark.parametrize('device, layers', [(None, None), ('auto', None), ('cpu', 0), ('gpu', 999), (' GPU ', 999)])
def test_device_setting_decides_where_the_model_runs(monkeypatch, device, layers):
    _, (payload,) = sent(monkeypatch, device)
    assert payload['options'].get('num_gpu') == layers
    assert payload['keep_alive'] == qwen.KEEP_ALIVE


def test_an_unknown_device_is_refused(monkeypatch):
    monkeypatch.setenv('FIGGY_DEVICE', 'cuda')
    with pytest.raises(ValueError, match='FIGGY_DEVICE'):
        qwen.runtime()


@pytest.mark.parametrize('device, failures', [('auto', 1), ('gpu', 2)])
def test_a_gpu_load_failure_still_falls_back_to_the_cpu(monkeypatch, device, failures):
    errors = [HTTPError('http://localhost', 500, 'Error', {}, io.BytesIO(
        json.dumps({'error': 'CUDA error: unable to allocate CUDA0 buffer'}).encode())) for _ in range(failures)]
    runtime, payloads = sent(monkeypatch, device, *errors)
    assert payloads[-1]['options']['num_gpu'] == 0 and payloads[-1]['options']['num_batch'] == 64
    assert runtime.status()['execution_mode'] == 'CPU recovery'


@pytest.mark.parametrize('in_video, mode', [(100, 'Ollama GPU'), (40, 'Ollama GPU + CPU (40% in video memory)'),
                                            (0, 'Ollama CPU'), (None, 'Ollama automatic')])
def test_status_reports_where_the_model_really_is(in_video, mode):
    runtime = OllamaRuntime(model='test-only')
    models = [] if in_video is None else [{'name': 'test-only:latest', 'size': 100, 'size_vram': in_video}]
    with patch('services.providers.ollama.urlopen', return_value=io.BytesIO(json.dumps({'models': models}).encode())):
        assert runtime.status()['execution_mode'] == mode


def test_unload_frees_only_a_model_this_app_loaded():
    runtime = OllamaRuntime(model='test-only')
    with patch('services.providers.ollama.urlopen') as call:
        runtime.unload()
    call.assert_not_called()
    runtime.used = True
    with patch('services.providers.ollama.urlopen', return_value=io.BytesIO(b'{}')) as call:
        runtime.unload()
    assert json.loads(call.call_args.args[0].data) == {'model': 'test-only', 'keep_alive': 0}


@pytest.mark.parametrize('cut, kept', [
    ('You tried. Then you sto', 'You tried.'),
    ('It costs 3.50 and Dr. Who would not pa', 'It costs 3.50 and Dr. Who would not…'),
    ('Wait... you honestly thought that was a', 'Wait... you honestly thought that was…'),
    ('A whole sentence.', 'A whole sentence.'),
])
def test_a_capped_reply_ends_on_a_full_sentence(cut, kept):
    assert qwen.whole_sentences(cut) == kept


def answered(text, replies, *, tools=True, seconds=0, reason='stop'):
    runtime = qwen.runtime()
    clock = iter(range(1000))
    queue, limits, offered, shown = iter(replies), [], [], []

    def generate(messages, strength, limit, cancel, emit, **kwargs):
        limits.append(limit)
        offered.append('tools' in kwargs)
        emit(next(queue))
        return GenerationResult(2, .1, reason)

    with patch.object(runtime, 'generate', side_effect=generate), \
         patch('services.comic.qwen.time.monotonic', side_effect=lambda: next(clock) * seconds):
        reply, _, _, context = qwen.answer(runtime, text, [], (), threading.Event(), shown.append,
                                           tools=tools, options=GenerationOptions(.8))
    assert ''.join(shown) == reply
    return reply, context['attempts'], limits, offered


def test_chat_is_capped_and_a_request_has_room_for_a_tool_call():
    assert answered('I bought a drum kit', ['Noted.'])[2] == [qwen.MAX_TOKENS]
    assert answered('Save a note that the tests pass', ['Noted.'])[2] == [qwen.TOOL_TOKENS]
    assert answered('Save a note that the tests pass', ['Noted.'], tools=False)[2] == [qwen.MAX_TOKENS]


def test_a_capped_reply_is_trimmed_before_it_is_shown():
    assert answered('I bought a drum kit', ['Brave. The neighbours will not agr'], reason='length')[0] == 'Brave.'


def test_retries_stop_when_the_time_is_spent_and_the_best_reply_is_used():
    echo, fresh = 'I bought a drum kit. Sure.', 'The neighbours have started a petition.'
    assert answered('I bought a drum kit', [echo, fresh])[:2] == (fresh, 2)
    assert answered('I bought a drum kit', [echo, fresh], seconds=qwen.RETRY_SECONDS)[:2] == (echo, 1)


def test_the_last_try_drops_the_tool_list_and_is_checked_like_the_others():
    reply, attempts, _, offered = answered('I bought a drum kit', ['', '', '', '"Brave."'], seconds=qwen.RETRY_SECONDS)
    assert (reply, attempts, offered) == ('Brave.', 4, [True, True, True, False])


@pytest.mark.parametrize('said, kept', [
    ("You're still using that same broken tap, aren't you? Brave.", "You're using that same broken tap. Brave."),
    ('You’re still at home—aren’t you?', 'You’re at home.'),
    ('You are still not ready.', 'You are not ready.'),
    ("Nine stations? You're still here.", "Nine stations? You're still here."),
    ("You're not even trying, are you?", "You're not even trying."),
    ("Nine hours? You're still here. What's your excuse?", "Nine hours? What's your excuse?"),
    ("Why aren't you dressed? Still water runs deep.", "Why aren't you dressed? Still water runs deep."),
])
def test_worn_phrases_are_cut_without_breaking_the_sentence(said, kept):
    assert qwen.unworn(said) == kept


def test_a_worn_opening_starts_again_at_once_and_only_twice():
    worn, fresh = "You're still broke.", 'The drummer has entered the lease.'
    assert answered('I bought a drum kit', [worn, fresh], seconds=qwen.RETRY_SECONDS)[:2] == (fresh, 1)
    reply, attempts, limits, _ = answered('I bought a drum kit', [worn] * 3, seconds=qwen.RETRY_SECONDS)
    assert (reply, attempts, len(limits)) == ("You're broke.", 1, 3)
    late = "Nine whole drums and one tiny flat, and you're still broke."
    assert answered('I bought a drum kit', [late], seconds=qwen.RETRY_SECONDS)[:2] == (late.replace('still ', ''), 1)


class FakeWhisper:
    def __init__(self, path, *, device, fails, **_kwargs):
        self.model, self.fails = SimpleNamespace(device=device), fails

    def transcribe(self, audio, **_kwargs):
        def segments():
            if self.model.device == 'cuda' and self.fails.pop(0):
                raise RuntimeError('Library cublas64_12.dll is not found or cannot be loaded')
            yield SimpleNamespace(text=' Heard. ', avg_logprob=-.1, no_speech_prob=.1)
        return segments(), None


def whisper(monkeypatch, fails, *, free=3000, device=None):
    made = []

    def build(*args, **kwargs):
        made.append(kwargs['device'])
        return FakeWhisper(*args, fails=fails, **kwargs)

    monkeypatch.setenv('FIGGY_DEVICE', device or 'auto')
    monkeypatch.setattr(whisper_speech, '_gpu_failed', False)
    monkeypatch.setattr(whisper_speech, 'free_video_memory', lambda: free)
    monkeypatch.setattr('ctranslate2.get_cuda_device_count', lambda: 1)
    monkeypatch.setattr('faster_whisper.WhisperModel', build)
    monkeypatch.setattr('faster_whisper.utils.download_model', lambda *_args, **_kwargs: 'unused')
    whisper_speech._load_model.cache_clear()
    try:
        return whisper_speech.transcribe(bytes(3200)), made
    finally:
        whisper_speech._load_model.cache_clear()


@pytest.mark.parametrize('fails, settings, made', [
    ([False, False], {}, ['cuda']),
    ([True], {}, ['cuda', 'cpu']),  # the libraries are missing, found by the warm-up
    ([False, True], {}, ['cuda', 'cpu']),  # memory runs out on a later recording
    ([], {'free': 700}, ['cpu']),  # the chat model has the memory
    ([], {'device': 'cpu'}, ['cpu']),
    ([False, False], {'free': 700, 'device': 'gpu'}, ['cuda']),
])
def test_whisper_uses_the_gpu_only_when_it_works_and_fits(monkeypatch, fails, settings, made):
    pytest.importorskip('faster_whisper')
    assert whisper(monkeypatch, fails, **settings) == ('Heard.', made)


def spoken_early(text, *attempts, tools=True, calls=(), reason='stop', history=()):
    """Stream each attempt word by word. Return the reply, and each emitted piece with how much had been written by then."""
    runtime, queue, written, shown = qwen.runtime(), iter(attempts), [], []

    def generate(messages, strength, limit, cancel, emit, *, on_tool=None, **_kwargs):
        written.clear()
        for word in re.findall(r'\S+\s*', next(queue)):
            written.append(word)
            emit(word)
        for call in calls:
            on_tool(call)
        return GenerationResult(2, .1, reason)

    turns = [{'id': str(n), 'status': 'complete', 'request': {'prompt': 'Hi.'}, 'outputs': {'reply': reply}}
             for n, reply in enumerate(history)]
    with patch.object(runtime, 'generate', side_effect=generate):
        reply, found, _, _ = qwen.answer(runtime, text, turns, (), threading.Event(),
                                         lambda piece: shown.append((piece, len(written))), tools=tools, options=GenerationOptions(.8))
    assert found or ''.join(piece for piece, _ in shown) == reply
    return reply, shown, found


def test_the_first_sentence_is_released_while_the_rest_is_written():
    reply, shown, _ = spoken_early('I bought a drum kit', 'The neighbours have a petition. Dr. Rao signed it twice. Good.')
    assert reply == 'The neighbours have a petition. Dr. Rao signed it twice. Good.'
    # Each waits only for the word that shows the sentence is over. The short last one comes at the end.
    assert shown == [('The neighbours have a petition.', 6), (' Dr. Rao signed it twice.', 11), (' Good.', 11)]


@pytest.mark.parametrize('text, attempts, reply', [
    # A bad first sentence is never spoken: he repeats the message, or an earlier reply.
    ('I bought a drum kit', ['I bought a drum kit. Then what happened next.', 'The neighbours have a petition. Sign it.'],
     'The neighbours have a petition. Sign it.'),
    ('It rained all day', ['The lease has a clause for this. Read it.', 'The clouds had notice. You did not.'],
     'The clouds had notice. You did not.'),
    # Quotes around a whole reply still go.
    ('I bought a drum kit', ['"The neighbours have a petition. Sign it."'], 'The neighbours have a petition. Sign it.'),
])
def test_a_reply_that_may_be_replaced_is_held_until_it_is_accepted(text, attempts, reply):
    found, _, _ = spoken_early(text, *attempts, history=['Read it: the lease has a clause for this.'])
    assert found == reply  # The helper checks that nothing else was emitted.


def test_nothing_is_spoken_before_a_likely_tool_call():
    call = {'name': 'timer', 'arguments': {'action': 'start'}}
    reply, shown, calls = spoken_early('Set a timer for ten minutes', 'I will set that now. One moment please.', calls=[call])
    assert calls == [call] and shown == []
    # In plain chat the reply has been heard, so a late call is dropped.
    reply, shown, calls = spoken_early('Meet my friend Rahul', 'Good evening to you, Rahul. He owes you money.', calls=[call])
    assert reply == 'Good evening to you, Rahul. He owes you money.' and calls == []


def test_a_capped_reply_keeps_only_whole_sentences_after_an_early_release():
    assert spoken_early('I bought a drum kit', 'The neighbours have a petition. They will not agr', reason='length')[0] == 'The neighbours have a petition.'


class Stuck:
    """A runtime whose graphics card load failed at launch."""
    def __init__(self, works):
        self.runtime, self.works, self.loads = OllamaRuntime(model='test-only'), iter(works), 0
        self.runtime.cpu_recovery, self.runtime.model_bytes = True, 5 * 10 ** 9

    def load(self):
        self.loads += 1
        if not next(self.works):
            self.runtime.cpu_recovery = True  # as generate() does after a failed load


def test_a_model_on_the_cpu_moves_back_when_idle_and_memory_allows(tmp_path, monkeypatch):
    desktop = Desktop(tmp_path)
    stuck = Stuck([False, True])
    desktop.comedian, now, free = stuck.runtime, [1000.0], [2 * 10 ** 9]
    desktop.load_model, desktop.last_used = stuck.load, 0
    monkeypatch.setattr('services.providers.ollama.free_memory', lambda: free[0])
    monkeypatch.setattr('scripts.figgy_desktop.time.monotonic', lambda: now[0])
    seen = []

    def wait(seconds):
        now[0] += seconds
        step = len(seen)
        seen.append((stuck.loads, bool(desktop.slow_reason()) and 'short of memory' in desktop.slow_reason()))
        if step == 1:
            free[0] = 9 * 10 ** 9
            desktop.last_used = now[0]  # someone is using it
        return step == 12
    monkeypatch.setattr(desktop.closing, 'wait', wait)
    desktop.watch_gpu()
    loads = [count for count, _ in seen]
    assert loads[:4] == [0] * 4 and seen[1][1]  # short of memory, then in use
    assert loads[4:9] == [1, 1, 1, 1, 2] and loads[-1] == 2  # after a failure it waits a minute, and then it stays put
    assert not stuck.runtime.cpu_recovery and desktop.slow_reason() is None


def test_leaving_the_cpu_unloads_the_copy_there_first():
    runtime = OllamaRuntime(model='test-only')
    runtime.cpu_recovery = runtime.used = True
    order = []
    with patch.object(runtime, 'unload', side_effect=lambda: order.append('unload')):
        assert runtime.retry_gpu(lambda: order.append(runtime.cpu_recovery))
        assert order == ['unload', False]
        with pytest.raises(OSError):
            runtime.retry_gpu(lambda: (_ for _ in ()).throw(OSError()))
    assert runtime.cpu_recovery
