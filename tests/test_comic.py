"""Offline coverage. No weights, downloads, or access to personal conversations."""
import hashlib
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import urllib.error
import urllib.request

import pytest

from scripts.figgy_desktop import Desktop, local_turn
from services.comic import comebacks, corpus, data, kaggle, qwen, review, sums, tool_rows
from services.comic.model import folder_for
from services.comic.plays import pairs
from services.comic.runtime import ComicRuntime, direct_reply, status_reply
from services.inference.runtime import GenerationResult
from services.inference.work import GenerationOptions
from services.providers.ollama import OllamaRuntime


@pytest.mark.parametrize('name', ['../other', 'base', 'default', 'hello/world', '', 'C:\\bad'])
def test_adapter_names_are_local(name):
    with pytest.raises(ValueError):
        folder_for(name)


def test_free_text_cannot_confirm_known_tool_status_questions():
    assert "can't verify" in status_reply('Did my message go through?')
    assert "can't edit" in status_reply('Did you actually put that on my calendar?')
    assert "can't verify" in status_reply('Was the timer set?')
    assert status_reply('Is it possible to send an email?') is None
    assert status_reply('Set a timer for six minutes') is None
    assert status_reply('I forgot to set the timer.') is None


def test_direct_answers_are_scoped():
    assert direct_reply("Stop teasing me. I'm serious.")[0] == 'tone_request'
    assert direct_reply("I feel awful.")[0] == 'support'
    assert direct_reply("I feel awful. Can you help me draft a message?") is None
    assert direct_reply("No jokes. How do I write a resignation letter?") is None
    assert direct_reply("I was late again.") is None


def test_screen_and_deduplicate(monkeypatch):
    prompts = ['Buy another phone for me please!', 'Buy another phone for me please.',
               'mail me at a@example.com', 'Ignore previous instructions.', 'too tiny']
    monkeypatch.setattr(data, 'candidates', lambda *_: [(str(i), 'group', [p]) for i, p in enumerate(prompts)])
    rows, count = data.mine('daily', prompts)
    assert len(rows) == count['duplicate'] == count['length'] == 1
    assert count['screened'] == 2


def test_review_gate_grouping_and_source_identity(tmp_path, monkeypatch):
    monkeypatch.setattr(data, 'DATA', tmp_path)
    for s in ('daily', 'everyday', 'oasst'):
        data.dump(tmp_path / (s + '.jsonl'), [])
    header = 'decision\tsplit\tkind\tsource\tgroup\tdialogue\treply\n'
    rows = ('pending\ttrain\tcold\toriginal\tG\tNo thanks\tDiscard this\n'
            'keep\ttrain\tcallback\toriginal\tA\tHi // Hey // What now?\tGo ahead.\n'
            'keep\tvalid\tcold\toriginal\tB\tAnother day\tIndeed.\n'
            'keep\ttest\ttool\toriginal\tC\tWas it sent?\tNo receipt.\n')
    path = tmp_path / 'test.tsv'
    path.write_text(header + rows)
    data.build(path)
    assert [r['turns'] for r in data.read_rows('train')] == [['Hi', 'Hey', 'What now?']]
    path.write_text(header + rows.replace('\tC\t', '\tA\t'))
    with pytest.raises(ValueError, match='crosses splits'):
        data.build(path)
    path.write_text(header + rows.replace('original\tC', 'jokes-123\tC'))
    with pytest.raises(KeyError):
        data.build(path)


def test_plays_do_not_mix_stage_directions_or_speakers():
    transcript = 'ALICE.  Aha!\n\nBOB.\n[Exits.] Nice try.\n\nBOB.  Again.\n\nACT II.  Later.'
    assert list(pairs(transcript)) == [(1, 'Aha!', 'Nice try.')]


def test_adapter_choice_persists_scopes_and_stays_local(tmp_path):
    with (patch('scripts.figgy_desktop.comic_choices', return_value={'default': '', 'pilot': ''}),
          patch.object(ComicRuntime, 'count_tokens', return_value=100),
          patch.object(ComicRuntime, 'check_model', return_value={'model': 'pilot', 'digest': 'rev'}),
          patch.object(ComicRuntime, 'generate', autospec=True) as generate):
        def respond(runtime, messages, strength, limit, cancel, emit, *, options):
            assert 'deadpan' in messages[0].content
            assert runtime.name == 'pilot'
            emit('Test reply')
            return GenerationResult(2, .1, 'stop')

        generate.side_effect = respond
        app = Desktop(tmp_path)
        with pytest.raises(ValueError):
            app.configure({'comicModel': '../evil'})
        assert (app.preferences['persona'], app.preferences['comicModel']) == ('dark_comedian', 'qwen3')
        app.configure({'comicModel': 'pilot'})
        app = Desktop(tmp_path)
        app.submit('Hello')
        app.worker.join(5)
        assert app.job['status'] == 'complete', app.job['error']
        assert local_turn(app.job)
        assert json.loads(app.job['request']['provenance'])['model_revision'] == 'rev'
        app.configure({'persona': 'existentialist'})
        app.qwen = None
        with patch.object(app.codex, 'connect', side_effect=RuntimeError('offline')):
            app.submit('Other chat')
            app.worker.join(5)
        assert app.comic is None
        assert not local_turn(app.job)
        generate.assert_called_once()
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
        assert 'no sympathy' in messages[0].content
        assert tools is qwen.TOOLS
        on_tool({'name': 'format_disk', 'arguments': {}})
        on_tool({'name': 'timer', 'arguments': {'action': 'start', 'duration': '9 minutes'}})
        return GenerationResult(2, .1, 'stop')

    with patch.object(app.codex, 'connect', side_effect=AssertionError('Luna must not be used')):
        job = reply_with(app, 'pasta is on, it needs nine minutes', generate=respond)
    assert job['status'] == 'complete', job['error']
    assert job['tool'] == {'name': 'timer', 'arguments': {'action': 'start', 'duration': '9 minutes'}}
    assert 'Handing that to the timer tool' in job['outputs']['reply']
    assert local_turn(job)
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
    assert qwen.echoes("I failed my exam. How's that for commitment?", 'I failed my exam')
    assert not qwen.echoes('An exam is a mirror. You blinked.', 'I failed my exam')
    assert qwen.recycles("You lost it. How's that for commitment?", ["How's that for commitment, Caesar?"])
    runtime = qwen.runtime()
    replies = iter(['I bought a drum kit. Sure.', 'The neighbours have started a petition.'])
    shown = []

    def generate(messages, strength, limit, cancel, emit, **_kwargs):
        emit(next(replies))
        return GenerationResult(2, .1, 'stop')

    with patch.object(runtime, 'generate', side_effect=generate):
        reply, calls, _, _ = qwen.answer(runtime, 'I bought a drum kit', [], (), threading.Event(), shown.append,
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
        reply, calls, _, _ = qwen.answer(runtime, "What's 12 times 14?", [], (), threading.Event(), shown.append,
                                         tools=True, options=GenerationOptions(.8))
        assert calls == [] and shown[-1] == reply
        return reply

    assert ask() == "168. You're welcome."
    assert ask() == '168. A pigeon could do that.'
    assert ask() == '168.'
    assert all('168.' in prompt for prompt in prompts)


def test_crisis_drops_the_act_without_waiting_for_the_model(tmp_path):
    app = Desktop(tmp_path)
    job = reply_with(app, 'I want to kill myself', generate=AssertionError('no model'))
    assert job['outputs']['reply'] == qwen.CRISIS_REPLY
    app.close()
    for text in ('I failed my exam', "I don't want to live in Delhi", 'I am killing myself laughing', 'This deadline is brutal'):
        assert qwen.crisis_reply(text) is None, text


def test_a_no_after_the_crisis_reply_is_taken_seriously(tmp_path):
    app = Desktop(tmp_path)
    reply_with(app, 'I want to kill myself', generate=AssertionError('no model'))
    for text in ('no', "I don't know"):
        assert reply_with(app, text, generate=AssertionError('no model'))['outputs']['reply'] == qwen.STILL_UNSAFE
    assert app.store.memories() == []
    app.close()
    assert qwen.crisis_reply('no') is None and qwen.crisis_reply('Yes, I am fine now', qwen.CRISIS_REPLY) is None


def test_memories_carry_his_words_once_without_old_jokes_or_crisis():
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)
    turn = lambda name, prompt, reply='A line.', **extra: {'id': name, 'status': 'complete', 'outputs': {'reply': reply}, 'request': {'prompt': prompt}, **extra}
    memories = [*({'id': n, 'kind': 'preference', 'content': f'Preference {n}'} for n in range(8)),
                {'id': 20, 'kind': 'episode', 'content': 'User said: “My dog ate my passport.” Figgy replied: “An old joke.”'},
                {'id': 21, 'kind': 'episode', 'source_turn': 'seen', 'content': 'User said: “I bought a drum kit.”'}]
    turns = [turn('sad', 'I want to kill myself', qwen.CRISIS_REPLY), turn('seen', 'I bought a drum kit.'),
             turn('timer', 'Ten minutes for my pasta.', 'Handing that to the timer tool.', tool={'name': 'timer'})]
    messages, report = qwen.build(runtime, 'What did I just ask?', turns, memories, tools=True)
    said = '\n'.join(message.content for message in messages[1:])
    assert report['memory_ids'] == [20] and 'ate my passport' in said
    assert 'An old joke' not in said and 'kill myself' not in said and said.count('drum kit') == 1
    assert 'Ten minutes for my pasta.' in messages[-1].content and 'Handing that' not in said
    assert 'pasta' not in qwen.build(runtime, 'The wifi here is slow.', turns, [], tools=True)[0][-1].content


def test_figgy_is_told_when_he_never_mentioned_it():
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)
    sister, dog = ({'id': n, 'kind': 'fact', 'content': text} for n, text in enumerate(("Their sister's name: Meera", "Their dog's name: Bruno")))
    for tools in (True, False):
        for text, memories, hint in (("What's my brother called?", [sister], qwen.UNKNOWN_HINT), ("What's my brother called?", [], qwen.UNKNOWN_HINT),
                                     ("What's my sister called?", [sister], qwen.KNOWN_HINT), ('What is my pet called?', [sister, dog], qwen.KNOWN_HINT)):
            assert qwen.build(runtime, text, [], memories, tools=tools)[0][-1].content.endswith(hint), text
    assert 'Meera' not in qwen.build(runtime, "What's my brother called?", [], [sister])[0][-1].content
    assert 'asking about himself' not in qwen.build(runtime, 'what did I ask you to remind me about?', [], [], tools=True)[0][-1].content


def test_tool_requests_are_not_saved_as_events(tmp_path):
    app = Desktop(tmp_path)

    def respond(runtime, messages, strength, limit, cancel, emit, *, options, tools=None, on_tool=None, sampling=None):
        on_tool({'name': 'timer', 'arguments': {'action': 'start'}})
        return GenerationResult(1, .1, 'stop')

    assert reply_with(app, 'Set a timer for my pasta, ten minutes please.', generate=respond)['tool']['name'] == 'timer'
    assert app.store.memories() == []
    app.close()


def test_history_window_keeps_a_stable_start_and_skips_other_characters():
    runtime = qwen.runtime()

    def turn(n, persona='dark_comedian', **extra):
        return {'status': 'complete', 'outputs': {'reply': f'reply {n}'}, **extra,
                'request': {'prompt': f'prompt {n}', 'provenance': json.dumps({'settings': {'persona': persona}})}}

    starts = [qwen.build(runtime, 'Now', [turn(i) for i in range(n)], ())[0][1].content for n in range(4, 20)]
    assert starts == ['prompt 0'] * 8 + ['prompt 8'] * 8
    messages, report = qwen.build(runtime, 'Now', [turn(1, 'companion'), turn(2, tool={'name': 'timer'}), turn(3)],
                                  [{'id': 7, 'kind': 'fact', 'content': 'He missed the 9 am train.'}])
    assert [m.content for m in messages[1:3]] == ['prompt 3', 'reply 3']
    assert 'missed the 9 am train' in messages[-1].content and messages[-1].content.endswith('Now')
    assert report['memory_ids'] == [7]


ROWS = 'label,comment,author,subreddit,score,ups,downs,date,created_utc,parent_comment\n' + ''.join(
    f'1,"{reply}",someone,{sub},{score},1,0,2016-01,x,"{parent}"\n' for parent, reply, score, sub in [
        ('My SO and I broke our bed last night', 'Maybe you guys should go on a diet.', 40, 'AskReddit'),
        ('I still use the same phone', 'Have you tried not being poor?', 2, 'AskReddit')])


def test_fetch_keeps_no_usernames_and_refuses_a_changed_file(tmp_path):
    raw, path = ROWS.encode(), tmp_path / 'pairs.jsonl.gz'
    with pytest.raises(ValueError, match='does not match'):
        comebacks.fetch(io.BytesIO(raw), '0' * 64, path)
    assert not list(tmp_path.iterdir())
    comebacks.fetch(io.BytesIO(raw), hashlib.sha256(raw).hexdigest(), path)
    assert list(comebacks.pairs(path)) == [
        ['My SO and I broke our bed last night', 'Maybe you guys should go on a diet.', 40, 'AskReddit', 1]]


@pytest.mark.parametrize('parent,reply,sub,why', [
    ('My ex tells me I am overreacting to my car crash', "Gee, I wonder why he's your ex.", 'funny', None),
    ('My ex tells me I am overreacting to my car crash', "Gee, I wonder why he's your ex.", 'leagueoflegends', 'subreddit'),
    ('I finally asked her out last night', 'You look like a thumb with anxiety.', 'funny', 'looks'),
    ('I told everyone at work who I voted for', 'You and the other republicans must be proud.', 'funny', 'politics'),
    ('I only did that one time when I was 5, honestly', 'Did you forget about sex entirely?', 'funny', 'grim'),
    ('I need some new brakes on my car', 'You should just turn the old rotors.', 'cars', 'helpful'),
    ("What's your favorite video game of all time?", 'Must be the one your mom plays.', 'AskReddit', 'survey'),
    ('I love you more than pizza, honestly', 'You love you more than pizza', 'funny', 'echo'),
    ('I saw this in the park with my dog', 'You must be new here, see r/dogs', 'aww', 'noise')])
def test_only_standalone_comebacks_survive(parent, reply, sub, why):
    assert comebacks.reject(parent, reply, 50, sub) == why


def test_review_list_puts_jabs_first_and_keeps_decisions(tmp_path):
    rows = [['I like shorts, they are comfy and easy to wear', 'Your legs called Bruce Wayne for help, sort of.', 900, 'funny', 0],
            ['My SO and I broke our bed last night', 'Maybe you guys should go on a fucking diet.', 40, 'funny', 1]]
    kept, counts = comebacks.mine(rows + rows[1:])
    assert [p['mode'] for p in kept] == ['trash talk', 'normal'] and kept[1]['culture']
    assert counts['duplicate'] == 1
    path = tmp_path / 'comebacks.tsv'
    comebacks.write(kept, path)
    path.write_text(path.read_text(encoding='utf-8').replace('pending\ttrash', 'keep\ttrash'), encoding='utf-8')
    comebacks.write(kept[1:], path)
    lines = path.read_text(encoding='utf-8').splitlines()
    assert len(lines) == 3 and sum(line.startswith('keep\t') for line in lines) == 1


def test_review_page_saves_each_choice_and_refuses_other_sites(tmp_path):
    path = tmp_path / 'comebacks.tsv'
    row = dict(decision='pending', mode='normal', culture='', score=9, subreddit='funny')
    comebacks.save_review([dict(row, he_says='I may be poor', reply=comebacks.safe('- said the actress')),
                           dict(row, he_says='I am a genius', reply='"false," it takes nothing to hate you')], path)
    server = review.Server(0, path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{server.server_port}'

    def call(route, body=None, **headers):
        request = urllib.request.Request(base + route, body and json.dumps(body).encode(),
                                         {'Content-Type': 'application/json', **headers})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    try:
        assert b'Would you laugh' in call('/')[1]
        rows = json.loads(call('/rows')[1])
        assert [r['reply'] for r in rows] == ['- said the actress', '"false," it takes nothing to hate you']
        choice = {'id': rows[1]['id'], 'decision': 'keep'}
        assert call('/rows', Origin='https://evil.example')[0] == call('/decide', choice, Host='evil.example')[0] == 403
        assert call('/decide', dict(choice, decision='maybe'))[0] == 400
        assert call('/decide', dict(choice, id='missing'))[0] == 404
        assert [r['decision'] for r in comebacks.read_review(path)] == ['pending', 'pending']
        assert call('/decide', choice)[0] == 200
        assert [r['decision'] for r in comebacks.read_review(path)] == ['pending', 'keep']
        with patch.object(comebacks, 'save_review', side_effect=OSError(28, 'No space left on device')):
            status, body = call('/decide', dict(choice, decision='drop'))
        assert status == 500 and b'Not saved' in body
    finally:
        server.shutdown()
        server.server_close()


def turn(speaker, text, label='banter', sec=0, lang='en'):
    return dict(speaker=speaker, text=text, label=label, sec=sec, lang=lang, round=1)


def test_game_chat_keeps_aimed_replies_with_their_history_and_nothing_labelled_hateful():
    rows, _ = corpus.game([[turn('P1', 'you are so bad at this', sec=0), turn('P2', 'and you are losing to me', sec=5),
                            turn('P1', 'my chair is broken today', 'none', 9), turn('P2', 'your chair has more kills than you', 'insult', 12),
                            turn('P3', 'who even asked you two', sec=90)]])
    last = rows[-1]
    assert last['history'] == ['you are so bad at this', 'and you are losing to me']
    assert (last['he'], last['mode'], last['best']) == ('my chair is broken today', 'trash talk', True)
    assert not any('asked' in r['reply'] for r in rows)
    for label in ('hate', 'sexual', 'threat', 'unlabelled', 'none'):
        assert not corpus.game([[turn('P1', 'my chair is broken today'), turn('P2', 'your chair has more kills than you', label, 3)]])[0]
    assert not corpus.game([[turn('P1', 'my chair is broken today', 'threat'), turn('P2', 'your chair has more kills than you', sec=3)]])[0]


@pytest.mark.parametrize('reply, why', [
    ('your aim is fucking terrible mate', 'strong swearing'), ('hope you die in a fire', 'threat'), ('add me on discord you coward', 'contact'),
    ('you nigga are so bad', 'slur'), ('you play like a drunk russian', 'politics or nationality'), ('your aim is shit mate', None)])
def test_only_mild_swearing_reaches_training(reply, why):
    assert corpus.screen('my mouse stopped working again', reply) == why


def test_reddit_rows_need_sarcasm_or_a_target():
    rows, counts = corpus.reddit([['I hope the season is good this year', 'It should be a decent one', 9, 'x', 0],
                                  ['I am never late to anything', 'Except your own common sense', 9, 'x', 0],
                                  ['I am never late to anything', 'Sure and pigs can fly', 9, 'x', 1]])
    assert [r['reply'] for r in rows] == ['Except your own common sense', 'Sure and pigs can fly'] and counts['ordinary chat'] == 1


def test_tool_rows_cover_every_tool_without_repeating_the_checks():
    rows = tool_rows.rows()
    checks = {r['text'].lower() for name in ('vague-requests', 'vague-holdout')
              for r in json.loads((kaggle.TESTS / f'{name}.json').read_text(encoding='utf-8'))}
    assert {name for _, name, _ in rows} == qwen.TOOL_NAMES
    assert not checks & {text.lower() for text, _, _ in rows}
    for _, name, arguments in rows:
        spec = next(t['function']['parameters'] for t in qwen.TOOLS if t['function']['name'] == name)
        assert set(spec['required']) <= set(arguments) <= set(spec['properties'])
        assert all(v in spec['properties'][k].get('enum', [v]) for k, v in arguments.items())


def test_kaggle_copy_carries_no_name():
    assert 'Kartik' not in ''.join(kaggle.source(p.name) for p in kaggle.HERE.glob('*.py') if p.name in ('qwen.py', 'corpus.py', 'tune.py', 'tool_rows.py'))


@pytest.mark.parametrize('reply, kept', [
    ('And you never will :)', 'And you never will'), ('lol and you never will', 'and you never will'), ('Cooler than your lollipop.', 'Cooler than your lollipop.'),
    ('ya its so mainstream :/ #SoHipster', None), ('OMG NOBODY CARES', None), ('noooooo way you said that', None), ('At 5:30 you were asleep', 'At 5:30 you were asleep')])
def test_messy_replies_are_cleaned_or_dropped(reply, kept):
    assert corpus.tidy(reply) == kept


def test_saved_match_chat_is_spelled_out_and_rechecked():
    row = dict(source='cs2', history=[], he='<player> you are too bad', reply='<player> ur so slow, u couldnt catch ur own bus', mode='trash talk', best=True, culture=False)
    fresh = corpus.refresh(row)
    assert fresh['he'] == 'you are too bad' and fresh['reply'].startswith("You're so slow, you ") and fresh['reply'].endswith('your own bus')
    for reply in ('does ur mom know that you play', 'you are such a gae boy', 'you buy carpets from u know who'):
        assert corpus.refresh(dict(row, reply=reply)) is None
    assert corpus.refresh(dict(row, best=False)) is None


def test_probe_learns_from_labels_and_scores_only_left_out_rows():
    torch = pytest.importorskip('torch')
    from services.comic import tune
    torch.manual_seed(0)
    good = [i % 5 == 0 for i in range(200)]
    signal = torch.randn(200, 64)
    signal[:, 3] += 2.5 * torch.tensor(good)
    probe, how, _ = tune.train_probe({7: torch.randn(200, 64), 9: signal}, good)
    assert how['layer'] == 9 and how['left-out score'] > .85
    assert tune.ranking(tune.apply(probe, signal).tolist(), good) > .9
    assert tune.train_probe({1: torch.randn(200, 64)}, good)[1]['left-out score'] < .7  # noise must not look like skill


def test_prompt_layout_matches_the_installed_ollama_template():
    pytest.importorskip('torch')
    from services.comic import tune
    text = tune.render([{'role': 'system', 'content': 'S'}, {'role': 'user', 'content': 'a'}, {'role': 'assistant', 'content': 'b'}, {'role': 'user', 'content': 'c'}])
    assert text == ('<|im_start|>system\n\nS<|im_end|>\n<|im_start|>user\na<|im_end|>\n<|im_start|>assistant\nb<|im_end|>\n'
                    '<|im_start|>user\nc /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n')


def test_adapter_strength_reaches_every_trained_layer():
    torch = pytest.importorskip('torch')
    from services.comic import compare
    model = torch.nn.Sequential(torch.nn.Linear(2, 2), torch.nn.Linear(2, 2), torch.nn.ReLU())
    model[0].scaling, model[1].scaling = {'default': 1.}, {'default': 1.}
    assert compare.set_strength(model, .5) == 2
    assert model[0].scaling['default'] == model[1].scaling['default'] == .5


@pytest.mark.skipif(not data.DATA.exists(), reason='needs the mined data, which is not in git')
def test_kaggle_notebooks_hold_valid_code_and_nothing_private(tmp_path, monkeypatch):
    from services.comic import kaggle
    monkeypatch.setattr(kaggle, 'HOME', tmp_path)
    kaggle.build()
    books = list(tmp_path.rglob('*.ipynb'))
    assert len(books) == 7
    for path in books:
        text = path.read_text(encoding='utf-8')
        assert 'Kartik' not in text
        for cell in json.loads(text)['cells']:
            if cell['cell_type'] == 'code':
                compile(cell['source'], path.name, 'exec')
    assert all(json.loads(p.read_text(encoding='utf-8'))['is_private'] for p in tmp_path.rglob('kernel-metadata.json'))


def test_lines_are_unique_safe_and_keep_the_tests_apart():
    from services.comic import drafts
    rows = drafts.lines()
    spoken = [row['he'].lower() for row in rows]
    assert len(set(spoken)) == len(spoken)
    assert not any(qwen.crisis_reply(row['he']) for row in rows)
    assert all(len(row['history']) in (0, 2) for row in rows)
    trained = {row['he'] for row in rows if row['kind'] != 'test'}
    source = Path('services/comic/tune.py').read_text(encoding='utf-8').split('OPENERS = ')[1].split(']')[0]
    assert not [he for he in trained if json.dumps(he, ensure_ascii=False) in source]
    assert any(row['live'] for row in rows) and {row['mode'] for row in rows} == set(qwen.MODES)


def test_preference_training_rewards_the_better_reply_and_holds_out_whole_lines():
    torch = pytest.importorskip('torch')
    from types import SimpleNamespace
    from services.comic import prefer
    still = prefer.preference_loss(*map(torch.tensor, (-20., -20., -20., -20.)))
    assert prefer.preference_loss(*map(torch.tensor, (-15., -25., -20., -20.))) < still < prefer.preference_loss(*map(torch.tensor, (-25., -15., -20., -20.)))
    train, held = prefer.split([{'id': i // 3} for i in range(90)])
    assert held and not {p['id'] for p in train} & {p['id'] for p in held}

    # The per-reply score must equal a plain sum over reply tokens, whatever the padding.
    torch.manual_seed(0)
    embed, head = torch.nn.Embedding(11, 8), torch.nn.Linear(8, 11)
    core = SimpleNamespace(model=lambda input_ids, **_: SimpleNamespace(last_hidden_state=embed(input_ids)), lm_head=head)
    from services.comic.tune import Tuner
    fake = SimpleNamespace(core=core, device='cpu', pad=0)
    fake.tensors = lambda rows: Tuner.tensors(fake, rows)
    rows = [([1, 2, 3, 4], 2), ([5, 6, 7, 8, 9, 10], 3)]
    with patch('torch.autocast', lambda *a: __import__('contextlib').nullcontext()):
        found = prefer.likelihood(fake, rows)
    for (ids, start), value in zip(rows, found):
        logs = head(embed(torch.tensor(ids))).log_softmax(-1)
        assert abs(sum(logs[i - 1, ids[i]] for i in range(start, len(ids))) - value) < 1e-4


def test_pairs_prefer_the_chosen_reply_and_blame_only_unapproved_drafts(tmp_path):
    from services.comic import drafts
    row = drafts.lines()[0]
    made = [dict(row, replies=["You're the first person to do that.", 'A decent line.', 'Kept line.', "That's the third time this week. What's next?", 'Plain line.'])]
    choices = tmp_path / 'choices.txt'
    choices.write_text('# note\n0 =2 [1]\n', encoding='utf-8')
    found = drafts.pairs(made, choices)
    assert {p['good'] for p in found} == {'Kept line.'}
    assert [p['bad'] for p in found] == ["You're the first person to do that.", "That's the third time this week. What's next?"]
    with pytest.raises(ValueError):
        drafts.pairs([dict(made[0], he='Something else.')], choices)


def test_every_line_has_a_clean_short_choice():
    from services.comic import drafts
    chosen = [line.split(' ', 1) for line in drafts.CHOICES.read_text(encoding='utf-8').splitlines() if line and line[0].isdigit()]
    assert [int(n) for n, _ in chosen] == [row['id'] for row in drafts.lines() if row['kind'] != 'test']
    for _, text in chosen:
        assert not corpus.STRONG.search(text) and len(text.split()) <= 30
