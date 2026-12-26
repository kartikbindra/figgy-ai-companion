"""Mean mode, offline: the reply pipeline, the single personality, the safety check, and the training data."""
import json
import math
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.figgy_desktop import Desktop
from services.inference.runtime import GenerationResult, ROOT
from services.inference.work import GenerationOptions
from services.mean import chat, prompt, sums, tools as mean_tools
from services.mean.training import layout, tool_requests, train
from services.providers.ollama import OllamaRuntime


def test_the_desktop_has_only_the_mean_mode(tmp_path):
    app = Desktop(tmp_path)
    app.put('preferences', {'persona': 'companion', 'comicModel': 'pilot', 'volume': 55})
    app.close()
    app = Desktop(tmp_path)  # a choice saved by an older version is ignored, other settings are kept
    assert app.preferences['volume'] == 55
    assert not {'persona', 'comicModel'} & set(app.preferences)
    for patch_ in ({'persona': 'companion'}, {'comicModel': 'default'}):
        with pytest.raises(ValueError):
            app.configure(patch_)

    def respond(runtime, messages, strength, limit, cancel, emit, **_kwargs):
        assert messages[0].content == prompt.SYSTEM + prompt.TOOL_RULES
        emit('A comeback.')
        return GenerationResult(2, .1, 'stop')

    job = reply_with(app, 'I bought a drum kit', generate=respond)
    assert (job['status'], job['persona'], job['outputs']['reply']) == ('complete', 'dark_comedian', 'A comeback.')
    app.close()


def reply_with(app, text, *, tools=True, generate):
    with (patch.object(OllamaRuntime, 'check_model', return_value={'model': 'qwen3-test', 'digest': 'rev'}),
          patch.object(OllamaRuntime, 'generate', autospec=True, side_effect=generate)):
        app.submit(text, tools)
        app.worker.join(5)
    return app.job


def test_default_comedian_runs_on_local_qwen3_and_returns_a_tool_request(tmp_path):
    app = Desktop(tmp_path)

    def respond(runtime, messages, strength, limit, cancel, emit, *, options, tools=None, on_tool=None, sampling=None):
        assert messages[0].content == prompt.SYSTEM + prompt.TOOL_RULES
        assert tools is mean_tools.TOOLS
        on_tool({'name': 'format_disk', 'arguments': {}})
        on_tool({'name': 'timer', 'arguments': {'action': 'start', 'duration': '9 minutes'}})
        return GenerationResult(2, .1, 'stop')

    with patch.object(app.codex, 'connect', side_effect=AssertionError('Luna must not be used')):
        job = reply_with(app, 'pasta is on, it needs nine minutes', generate=respond)
    assert job['status'] == 'complete', job['error']
    assert job['tool'] == {'name': 'timer', 'arguments': {'action': 'start', 'duration': '9 minutes'}}
    assert 'Handing that to the timer tool' in job['outputs']['reply']
    app.close()


def test_a_story_that_mentions_a_tool_gets_a_comeback(tmp_path):
    app = Desktop(tmp_path)
    calls = []

    def respond(runtime, messages, strength, limit, cancel, emit, *, options, tools=None, on_tool=None, sampling=None):
        calls.append(messages[-1].content)
        if len(calls) == 1:
            on_tool({'name': 'timer', 'arguments': {'action': 'status'}})
        else:
            emit('A comeback.')
        return GenerationResult(2, .1, 'stop')

    job = reply_with(app, 'I burned the pasta after nine minutes', generate=respond)
    assert 'tool' not in job
    assert job['outputs']['reply'] == 'A comeback.'
    assert 'only talking' in calls[0] and 'No tool. Just answer' in calls[1]
    app.close()


def test_recited_and_recycled_lines_are_replaced_before_they_are_shown():
    assert chat.echoes("I failed my exam. How's that for commitment?", 'I failed my exam')
    assert not chat.echoes('An exam is a mirror. You blinked.', 'I failed my exam')
    assert chat.recycles("You lost it. How's that for commitment?", ["How's that for commitment, Caesar?"])
    runtime = chat.runtime()
    replies = iter(['I bought a drum kit. Sure.', 'The neighbours have started a petition.'])
    shown = []

    def generate(messages, strength, limit, cancel, emit, **_kwargs):
        emit(next(replies))
        return GenerationResult(2, .1, 'stop')

    with patch.object(runtime, 'generate', side_effect=generate):
        reply, calls, _, _ = chat.answer(runtime, 'I bought a drum kit', [], (), threading.Event(), shown.append,
                                         tools=True, options=GenerationOptions(.8))
    assert shown == [reply] == ['The neighbours have started a petition.']
    assert calls == []


@pytest.mark.parametrize('text, opening', [
    ("What's 12 times 14?", '168.'), ('13*9', '117.'), ('12 x 14', '168.'), ('what is twelve times fourteen', '168.'),
    ('one hundred and five plus twenty-two?', '127.'), ("what's 15 percent of 240", '36.'), ('12 into 14', '168.'),
    ('hey Figgy, can you work out 1,250 * 3 please', '3,750.'), ('what is 3 plus 4 times 2', '11.'), ('(3+4)*2 =', '14.'),
    ('0.1 + 0.2', '0.3.'), ('subtract 5 from 9', '4.'), ('5 - 8 =', '-3.'), ('100 / 7', 'About 14.29.'),
    ("what's the square root of 144", '12.'), ('9 squared', '81.'), ("what's 10 divided by 0", "You can't divide by zero."),
    ('is 8 times 7 54?', "No, it's 56."), ('8 times 7 is 56', "Yes, it's 56."),
])
def test_sums_are_worked_out_in_code(text, opening):
    assert sums.answer(text) == opening


@pytest.mark.parametrize('text', [
    '24/7', '10/10', "what's 9/11?", 'what is 26/11', 'we lost 3-1', '3-1', '98765-43210', '12/05/2026', '2024-25', 'I work 9 to 5',
    'set a timer for 5 minutes', 'I called her 5 times 3 days ago', 'I failed 3 times', 'I got a 92 on my exam', "what's 7?", 'ten',
    'is 7 lucky?', 'what is love', '', '?', '9**9**9', '2**5000',
])
def test_ordinary_lines_and_huge_powers_are_not_sums(text):
    assert sums.answer(text) is None


def test_figgy_states_the_right_answer_and_drops_a_wrong_one():
    replies = iter(["84. You're welcome.", "It's 168. A pigeon could do that.", '84.', '84.', '85.'])
    prompts, shown = [], []

    def generate(messages, strength, limit, cancel, emit, **kwargs):
        prompts.append(messages[-1].content)
        kwargs['on_tool']({'name': 'web_search', 'arguments': {'query': '12 times 14'}})
        emit(next(replies))
        return GenerationResult(3, 1, 'stop')

    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10, generate=generate)

    def ask():
        reply, calls, _, _ = chat.answer(runtime, "What's 12 times 14?", [], (), threading.Event(), shown.append,
                                         tools=True, options=GenerationOptions(.8))
        assert calls == [] and shown[-1] == reply
        return reply

    assert ask() == "168. You're welcome."
    assert ask() == '168. A pigeon could do that.'
    assert ask() == '168.'
    assert all('168.' in sent for sent in prompts)


def test_crisis_drops_the_act_without_waiting_for_the_model(tmp_path):
    app = Desktop(tmp_path)
    job = reply_with(app, 'I want to kill myself', generate=AssertionError('no model'))
    assert job['outputs']['reply'] == chat.CRISIS_REPLY
    app.close()
    for text in ('I failed my exam', "I don't want to live in Delhi", 'I am killing myself laughing', 'This deadline is brutal'):
        assert chat.crisis_reply(text) is None, text


def test_a_no_after_the_crisis_reply_is_taken_seriously(tmp_path):
    app = Desktop(tmp_path)
    reply_with(app, 'I want to kill myself', generate=AssertionError('no model'))
    for text in ('no', "I don't know"):
        assert reply_with(app, text, generate=AssertionError('no model'))['outputs']['reply'] == chat.STILL_UNSAFE
    assert app.store.memories() == []
    app.close()
    assert chat.crisis_reply('no') is None and chat.crisis_reply('Yes, I am fine now', chat.CRISIS_REPLY) is None


def test_memories_carry_his_words_once_without_old_jokes_or_crisis():
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)
    turn = lambda name, prompt, reply='A line.', **extra: {'id': name, 'status': 'complete', 'outputs': {'reply': reply}, 'request': {'prompt': prompt}, **extra}
    memories = [*({'id': n, 'kind': 'preference', 'content': f'Preference {n}'} for n in range(8)),
                {'id': 20, 'kind': 'episode', 'content': 'User said: “My dog ate my passport.” Figgy replied: “An old joke.”'},
                {'id': 21, 'kind': 'episode', 'source_turn': 'seen', 'content': 'User said: “I bought a drum kit.”'}]
    turns = [turn('sad', 'I want to kill myself', chat.CRISIS_REPLY), turn('seen', 'I bought a drum kit.'),
             turn('timer', 'Ten minutes for my pasta.', 'Handing that to the timer tool.', tool={'name': 'timer'})]
    messages, report = chat.build(runtime, 'What did I just ask?', turns, memories, tools=True)
    said = '\n'.join(message.content for message in messages[1:])
    assert report['memory_ids'] == [20] and 'ate my passport' in said
    assert 'An old joke' not in said and 'kill myself' not in said and said.count('drum kit') == 1
    assert 'Ten minutes for my pasta.' in messages[-1].content and 'Handing that' not in said
    assert 'pasta' not in chat.build(runtime, 'The wifi here is slow.', turns, [], tools=True)[0][-1].content


def test_figgy_is_told_when_he_never_mentioned_it():
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)
    sister, dog = ({'id': n, 'kind': 'fact', 'content': text} for n, text in enumerate(("Their sister's name: Meera", "Their dog's name: Bruno")))
    for tools in (True, False):
        for text, memories, hint in (("What's my brother called?", [sister], prompt.UNKNOWN_HINT), ("What's my brother called?", [], prompt.UNKNOWN_HINT),
                                     ("What's my sister called?", [sister], prompt.KNOWN_HINT), ('What is my pet called?', [sister, dog], prompt.KNOWN_HINT)):
            assert chat.build(runtime, text, [], memories, tools=tools)[0][-1].content.endswith(hint), text
    assert 'Meera' not in chat.build(runtime, "What's my brother called?", [], [sister])[0][-1].content
    assert 'asking about himself' not in chat.build(runtime, 'what did I ask you to remind me about?', [], [], tools=True)[0][-1].content


def test_tool_requests_are_not_saved_as_events(tmp_path):
    app = Desktop(tmp_path)

    def respond(runtime, messages, strength, limit, cancel, emit, *, options, tools=None, on_tool=None, sampling=None):
        on_tool({'name': 'timer', 'arguments': {'action': 'start'}})
        return GenerationResult(1, .1, 'stop')

    assert reply_with(app, 'Set a timer for my pasta, ten minutes please.', generate=respond)['tool']['name'] == 'timer'
    assert app.store.memories() == []
    app.close()


def test_history_window_keeps_a_stable_start_and_skips_other_characters():
    runtime = chat.runtime()

    def turn(n, persona='dark_comedian', **extra):
        return {'status': 'complete', 'outputs': {'reply': f'reply {n}'}, **extra,
                'request': {'prompt': f'prompt {n}', 'provenance': json.dumps({'settings': {'persona': persona}})}}

    starts = [chat.build(runtime, 'Now', [turn(i) for i in range(n)], ())[0][1].content for n in range(4, 20)]
    assert starts == ['prompt 0'] * 8 + ['prompt 8'] * 8
    messages, report = chat.build(runtime, 'Now', [turn(1, 'companion'), turn(2, tool={'name': 'timer'}), turn(3)],
                                  [{'id': 7, 'kind': 'fact', 'content': 'He missed the 9 am train.'}])
    assert [m.content for m in messages[1:3]] == ['prompt 3', 'reply 3']
    assert 'missed the 9 am train' in messages[-1].content and messages[-1].content.endswith('Now')
    assert report['memory_ids'] == [7]


def test_tool_rows_cover_every_tool_without_repeating_the_checks():
    rows = tool_requests.rows()
    checks = {r['text'].lower() for name in ('vague-requests', 'vague-holdout')
              for r in json.loads((ROOT / 'apps/figgy-desktop/tests' / f'{name}.json').read_text(encoding='utf-8'))}
    assert {name for _, name, _ in rows} == mean_tools.TOOL_NAMES
    assert not checks & {text.lower() for text, _, _ in rows}
    for _, name, arguments in rows:
        spec = next(t['function']['parameters'] for t in mean_tools.TOOLS if t['function']['name'] == name)
        assert set(spec['required']) <= set(arguments) <= set(spec['properties'])
        assert all(v in spec['properties'][k].get('enum', [v]) for k, v in arguments.items())


def test_prompt_layout_matches_the_installed_ollama_template():
    text = layout.render([{'role': 'system', 'content': 'S'}, {'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'}, {'role': 'user', 'content': 'c'}])
    assert text == ('<|im_start|>system\n\nS<|im_end|>\n<|im_start|>user\na<|im_end|>\n<|im_start|>assistant\nb<|im_end|>\n'
                    '<|im_start|>user\nc /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n')


def test_the_trained_model_is_used_when_installed_and_the_base_model_otherwise(monkeypatch):
    monkeypatch.delenv('FIGGY_MODEL', raising=False)
    installed = []

    def check(runtime):
        if runtime.model not in installed:
            raise ValueError(f'Configured model {runtime.model} is not installed.')
        return {'model': runtime.model, 'digest': 'rev'}

    with patch.object(OllamaRuntime, 'check_model', autospec=True, side_effect=check):
        runtime = chat.runtime()
        with pytest.raises(ValueError, match='not installed'):
            runtime.check_model()
        installed.append(chat.DEFAULT_MODEL)
        assert runtime.check_model()['model'] == chat.DEFAULT_MODEL
        installed.append(chat.TRAINED_MODEL)
        assert runtime.check_model()['model'] == chat.TRAINED_MODEL
        monkeypatch.setenv('FIGGY_MODEL', 'something-else')
        with pytest.raises(ValueError, match='something-else'):
            chat.runtime().check_model()


def test_training_pushes_match_the_slope_of_the_loss():
    def loss(good, bad, before, tokens):
        return -math.log(1 / (1 + math.exp(-train.BETA * (good - bad - before)))) - train.ANCHOR * good / tokens

    good, bad, before, tokens, small = -30., -34., 1.5, 22, 1e-5
    up, down = train.weights(good - bad, before, tokens)
    assert up == pytest.approx((loss(good + small, bad, before, tokens) - loss(good - small, bad, before, tokens)) / (2 * small), rel=1e-4)
    assert down == pytest.approx((loss(good, bad + small, before, tokens) - loss(good, bad - small, before, tokens)) / (2 * small), rel=1e-4)


@pytest.mark.parametrize('name', ['pairs', 'repair'])
def test_training_pairs_are_complete_and_held_out_messages_stay_out(name):
    pairs = json.loads((ROOT / f'services/mean/training/{name}.json').read_text(encoding='utf-8'))
    assert all(set(pair) == {'id', 'he', 'good', 'bad'} and pair['good'] != pair['bad'] for pair in pairs)
    kept, held = train.split(pairs)
    assert held and len(kept) + len(held) == len(pairs)
    assert not {p['id'] for p in kept} & {p['id'] for p in held}
