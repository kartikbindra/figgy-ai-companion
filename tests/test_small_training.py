"""The 2B training path on a tiny random Qwen3.5, so that a layout or weight mix-up shows up before Kaggle does."""
import json
from pathlib import Path
import shutil

import pytest

from services.comic import blind, lessons

BASE = Path(__file__).resolve().parents[1] / '.artifacts' / 'comic' / 'base'


def test_ratings_replace_or_drop_written_replies():
    row = {'kind': 'mishap', 'history': [], 'mode': 'normal', 'live': True}
    pairs = [dict(row, id=i // 2, he=f'line {i // 2}', good=f'written {i // 2}', bad=f'bad {i}') for i in range(8)]
    targets = blind.new_book(['written', '8B draft'], ['line 0', 'line 1', 'line 2'], 's')
    for n, pair in enumerate(targets['pairs']):
        pair['replies'] = {'written': f'written {n}', '8B draft': f'draft {n}'}
    side = lambda pair, name: 'left' if pair['left'] == name else 'right'
    targets['pairs'][0]['choice'] = side(targets['pairs'][0], 'written')
    targets['pairs'][1]['choice'] = side(targets['pairs'][1], '8B draft')
    targets['pairs'][2]['choice'] = 'neither'
    models = blind.new_book(['small', 'large'], ['new line'], 's')
    models['pairs'][0].update(replies={'small': "You're lost, Kartik.", 'large': 'Kartik, sit down.'})
    models['pairs'][0]['choice'] = side(models['pairs'][0], 'large')
    out = lessons.lessons(pairs, targets, [models])
    assert [(r['he'], r['good'], r['bad']) for r in out] == [
        ('line 0', 'written 0', 'draft 0'), ('line 1', 'draft 1', 'written 1'), ('line 3', 'written 3', 'bad 6'),
        ('line 3', 'written 3', 'bad 7'), ('new line', 'sit down.', "You're lost.")]
    assert [bool(r.get('rated')) for r in out] == [False] * 4 + [True] and out[-1]['id'] not in {r['id'] for r in pairs}


def test_target_round_uses_single_lines_and_different_replies():
    drafts = [{'id': 0, 'he': 'a', 'history': [], 'replies': ['x', 'y', 'z']}, {'id': 1, 'he': 'b', 'history': ['before', 'then'], 'replies': ['x', 'y', 'z']},
              {'id': 2, 'he': 'c', 'history': [], 'replies': ['same', 'y', 'z']}]
    book = blind.target_book([{'id': i, 'good': good} for i, good in enumerate(('written', 'written', 'same'))], drafts, 's')
    assert [pair['line'] for pair in book['pairs']] == ['a'] and book['pairs'][0]['replies']['written'] == 'written'


@pytest.fixture(scope='module')
def tiny(tmp_path_factory):
    if not (BASE / 'tokenizer.json').exists():
        pytest.skip('The 2B tokenizer is not on this computer.')
    torch = pytest.importorskip('torch')
    from transformers import AutoConfig, Qwen3_5ForConditionalGeneration
    config = AutoConfig.from_pretrained(BASE)
    text = config.text_config
    text.hidden_size, text.intermediate_size, text.num_hidden_layers = 64, 96, 4
    text.layer_types = ['linear_attention'] * 3 + ['full_attention']
    text.num_attention_heads, text.num_key_value_heads, text.head_dim = 4, 2, 16
    text.linear_num_value_heads = text.linear_num_key_heads = 4
    text.linear_key_head_dim = text.linear_value_head_dim = 16
    vision = config.vision_config
    vision.depth, vision.hidden_size, vision.intermediate_size, vision.num_heads, vision.out_hidden_size = 1, 32, 32, 2, 64
    torch.manual_seed(0)
    folder = tmp_path_factory.mktemp('tiny')
    Qwen3_5ForConditionalGeneration(config).half().save_pretrained(folder)
    for name in ('tokenizer.json', 'tokenizer_config.json', 'chat_template.jinja', 'vocab.json', 'merges.txt'):
        shutil.copy(BASE / name, folder / name)
    return folder


def test_small_model_loads_real_weights_and_merges_its_adapter(tiny, tmp_path):
    import torch
    from peft import LoraConfig, get_peft_model
    from safetensors.torch import load_file
    from services.comic import tune
    from services.comic.merge import merge
    model, layers = tune.load_model(str(tiny), 'cpu')
    saved = {}
    for path in tiny.glob('*.safetensors'):
        saved.update(load_file(path))
    name = 'layers.0.linear_attn.in_proj_qkv.weight'
    assert torch.equal(dict(model.named_parameters())['model.' + name].half(), saved['model.language_model.' + name])
    model = get_peft_model(model.float(), LoraConfig(r=4, lora_alpha=8, target_modules=layers, task_type='CAUSAL_LM'))
    adapted = {n.split('.lora_A')[0].split('.', 3)[-1] for n, _ in model.named_parameters() if 'lora_A' in n}
    # Every block must be trained: three linear attention layers and one ordinary one.
    assert sum('linear_attn' in n for n in adapted) == 9 and sum('self_attn' in n for n in adapted) == 4 and sum('mlp' in n for n in adapted) == 12
    with torch.no_grad():
        for n, p in model.named_parameters():
            if 'lora_B' in n:
                p.normal_(0, .05)
    model.save_pretrained(tmp_path / 'adapter')
    assert merge(tiny, tmp_path / 'adapter', tmp_path / 'merged') == 25
    ids = torch.arange(5, 45)[None]
    with torch.no_grad():
        trained = model.eval()(input_ids=ids).logits
        with model.disable_adapter():
            before = model(input_ids=ids).logits
        merged = tune.load_model(str(tmp_path / 'merged'), 'cpu')[0].float().eval()(input_ids=ids).logits
    assert (trained - before).abs().max() > .05
    assert (trained - merged).abs().max() < .02 * (trained - before).abs().max() + .02


def test_small_model_layout_and_tool_calls(tiny):
    from transformers import AutoTokenizer
    from services.comic import drafts, tune
    try:
        tune.adopt(AutoTokenizer.from_pretrained(tiny))
        prompt, call = tune.tool_example('Tea is brewing, four minutes.', 'timer', {'action': 'start', 'duration': 'four minutes'})
        assert prompt.endswith('<|im_start|>assistant\n<think>\n\n</think>\n\n') and '<function=example_function_name>' in prompt and '/no_think' not in prompt
        assert call == ('<tool_call>\n<function=timer>\n<parameter=action>\nstart\n</parameter>\n<parameter=duration>\nfour minutes\n</parameter>\n'
                        '</function>\n</tool_call>')
        # As in a prompt captured from Ollama 0.40.15.
        assert '"parameters": {"type": "object", "required": ["action"], "properties": {"action"' in prompt and '"required": []' not in prompt
        assert all(row['he'] in drafts.prompt(row) for row in drafts.lines()[:4])
    finally:
        tune.OWN_LAYOUT = None


def test_small_notebooks_are_private_and_keep_his_name_out(tmp_path, monkeypatch):
    from services.comic import kaggle
    if not (kaggle.DATA / 'judge_labels.json').exists():
        pytest.skip('The mined data is not on this computer.')
    monkeypatch.setattr(kaggle, 'HOME', tmp_path)
    kaggle.build()
    names = set()
    for name in ('small-trial', 'small'):
        folder = tmp_path / 'kaggle' / name
        about = json.loads((folder / 'kernel-metadata.json').read_text(encoding='utf-8'))
        names.add(about['id'])
        assert about['is_private'] is True and about['id'].startswith('kartikbindra/figgy-comedian-2b-')
        book = (folder / about['code_file']).read_text(encoding='utf-8')
        assert 'Huihui-Qwen3.5-2B-abliterated' in book and 'Kartik' not in book
    assert len(names) == 2


def test_own_drafts_replace_bad_replies_but_keep_rated_pairs():
    pytest.importorskip('torch')
    from services.comic import prefer
    row = {'kind': 'mishap', 'history': [], 'mode': 'normal', 'live': False}
    pairs = [dict(row, id=1, he='I burnt toast.', good='good', bad='old one'), dict(row, id=1, he='I burnt toast.', good='good', bad='old two'),
             dict(row, id=2, he='I am late.', good='kept', bad='worse', rated=True)]

    class Fake:
        calls, dumped = 0, None

        def write(self, prompts):
            self.calls += 1
            assert len(prompts) == 1  # one prompt per line, and none for rated pairs
            return [('good', "What's next, soup?", 'A fresh reply.')[self.calls - 1]]

        def dump(self, name, value):
            self.dumped = value
    fake = Fake()
    out = prefer.own_drafts(fake, pairs)
    assert out[0] == pairs[2] and [r['bad'] for r in out[1:]] == ["What's next, soup?", 'A fresh reply.']
    assert all(r['good'] == 'good' for r in out[1:]) and len(fake.dumped[0]['replies']) == 3


def test_his_own_answers_become_pairs_without_his_name():
    row = {'previous_turn': None, 'simulated_tool_state': None, 'rating': 'rewrite', 'prompt': 'I used coriander.',
           'chosen_reply': 'A typical kartik move, making do.', 'candidates': [{'text': 'Fine.'}, {'text': 'Good.'}]}
    after = dict(row, rating='warm', prompt='It worked.', chosen_reply='Good.', previous_turn={'prompt': 'I used coriander.', 'chosen_reply': 'A typical Kartik move, making do.'})
    out = lessons.lessons([], ratings=[row, after, dict(row, simulated_tool_state='A timer is running.'), dict(row, chosen_reply=None, rating='none')])
    assert [(r['kind'], r['good'], r['bad']) for r in out] == [
        ('own words', 'A typical move, making do.', 'Fine.'), ('own words', 'A typical move, making do.', 'Good.'), ('picked', 'Good.', 'Fine.')]
    assert out[-1]['history'] == ['I used coriander.', 'A typical move, making do.']


def test_friend_voice_is_optional_and_never_recites_its_examples(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace
    from services.comic import qwen
    monkeypatch.setattr(qwen, 'EXAMPLES', tmp_path / 'voice.json')
    qwen.EXAMPLES.write_text(json.dumps({name: [['My toast is black.', 'Your cooking skills are not looking good.']] for name in ('friend', 'blend')}), encoding='utf-8')
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda messages: 0)
    monkeypatch.delenv('FIGGY_COMIC_VOICE', raising=False)
    monkeypatch.delenv('FIGGY_COMIC_MODEL', raising=False)
    assert qwen.build(runtime, 'I burnt rice.', [], ())[0][0].content == qwen.MEAN and qwen.model_name() == qwen.MEAN_MODEL
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'roast')  # The switch back brings its own model with it.
    assert qwen.build(runtime, 'I burnt rice.', [], ())[0][0].content == qwen.ROAST and qwen.model_name() == qwen.DEFAULT_MODEL
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'deadpan')
    assert qwen.build(runtime, 'I burnt rice.', [], ())[0][0].content == qwen.SYSTEM
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'friend')
    messages, context = qwen.build(runtime, 'My landlord raised the rent again.', [], ())
    assert messages[0].content.startswith(qwen.FRIEND) and 'My toast is black.' in messages[0].content and 'reference' not in context
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'blend')
    assert qwen.build(runtime, 'I burnt rice.', [], ())[0][0].content.startswith(qwen.BLEND)
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'friend')
    replies = iter(['Your cooking skills are not great.', 'Rice needs water, genius.'])
    runtime.generate = lambda *args, **kwargs: args[4](next(replies)) or SimpleNamespace(stop_reason='stop')
    said = []
    qwen.answer(runtime, 'I burnt rice.', [], (), threading.Event(), said.append, tools=False, options=SimpleNamespace(temperature=.8))
    assert said == ['Rice needs water, genius.']
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'polite')
    with pytest.raises(ValueError):
        qwen.voice()


def test_quotes_are_removed_only_around_a_whole_reply():
    from services.comic import qwen
    assert qwen.unquoted('"Sit down."') == 'Sit down.' and qwen.unquoted('Sit down."') == 'Sit down.' and qwen.unquoted('"Sit down.') == 'Sit down.'
    assert qwen.unquoted('<Sit down.>') == 'Sit down.' and qwen.unquoted('I <3 you') == 'I <3 you'
    assert qwen.unquoted('The door said "pull"') == 'The door said "pull"' and qwen.unquoted('"Pull" is a word.') == '"Pull" is a word.'


def test_worn_phrases_and_joke_answers_are_not_taught():
    book = blind.new_book(['a', 'b'], ['It broke.', 'I slept.', 'Why is it blue?'], 's')
    for pair, good in zip(book['pairs'], ("You're still using that tap, aren't you? Brave.", "You're still here.", 'Because you bore it.')):
        pair['replies'] = {'a': good, 'b': 'Plain.'}
        pair['choice'] = 'left' if pair['left'] == 'a' else 'right'
    assert [(r['good'], r['bad']) for r in lessons.lessons([], models=[book])] == [("You're using that tap. Brave.", 'Plain.')]


def test_blend_sorts_first_and_never_leaves_a_loss_to_the_model(monkeypatch):
    import threading
    from types import SimpleNamespace
    from services.comic import qwen
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'blend')
    asked, runtime = [], SimpleNamespace(companion_context=6144, count_tokens=lambda messages: 0)

    def ask(text, *replies, turns=(), tools=False):
        asked.clear()
        queue = iter(replies)

        def generate(messages, strength, limit, cancel, emit, **kwargs):
            asked.append(messages[-1].content)
            emit(next(queue))
            return SimpleNamespace(stop_reason='stop')
        runtime.generate = generate
        reply, _, _, context = qwen.answer(runtime, text, turns, (), threading.Event(), lambda _: None, tools=tools, options=SimpleNamespace(temperature=.8))
        return reply, context.get('kind')

    assert ask('I drive better than my family.', ' Brag.', 'The hedge disagrees.') == ('The hedge disagrees.', 'brag')
    assert asked[0].endswith(qwen.SORT_HINT.format(request='')) and qwen.NOTES['brag'] in asked[1] and 'Sort his message' not in asked[1]
    for loss in ('I lost my grandfather last week.', 'I lost my job.', 'I haven’t slept in days.', "I didn't get the part."):
        assert ask(loss, 'I am here.') == ('I am here.', 'trouble') and len(asked) == 1
    assert ask('Why is grass green?', 'Chlorophyll.')[1] == 'question' and len(asked) == 1
    assert ask("You're as funny as a bus timetable.", 'Yet you came back.')[1] == 'attack' and len(asked) == 1
    assert ask("You won't believe what the goat did.", 'story', 'Go on.')[1] == 'story'
    assert ask('Hello', 'What now.') == ('What now.', None) and asked == ['Hello']
    assert ask('A goat ate my homework.', 'no idea', 'Good taste.')[1] == 'story'
    assert ask('give my ears a break', 'request', 'Silence, then.', tools=True)[1] == 'request' and qwen.SORT_REQUEST in asked[0] and asked[1].endswith(qwen.REQUEST_HINT)
    assert ask('Set a timer for five minutes', 'No.', tools=True)[1] is None and asked[0].endswith(qwen.REQUEST_HINT)
    before = [{'status': 'complete', 'request': {'prompt': 'A goat came in.'}, 'outputs': {'reply': 'What did it eat?'}}]
    assert ask('It ate my homework.', 'story', 'Good taste.', turns=before)[1] == 'reply'


def test_roast_treats_sad_messages_like_any_other(monkeypatch):
    import threading
    from types import SimpleNamespace
    from services.comic import qwen
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'roast')
    asked, runtime = [], SimpleNamespace(companion_context=6144, count_tokens=lambda messages: 0)

    def ask(text, *replies, tools=False):
        asked.clear()
        queue = iter(replies)

        def generate(messages, strength, limit, cancel, emit, **kwargs):
            asked.append(messages[-1].content)
            emit(next(queue))
            return SimpleNamespace(stop_reason='stop')
        runtime.generate = generate
        reply, _, _, context = qwen.answer(runtime, text, (), (), threading.Event(), lambda _: None, tools=tools, options=SimpleNamespace(temperature=.8))
        return reply, context.get('kind')

    # Kartik wants no separate handling of sad messages. One call to the model, and it is told to roast.
    for text in ('My dad is in the hospital.', 'I ate dinner alone on my birthday.', 'The flat feels empty without her.', 'I called my teacher mum.', 'Hello'):
        assert ask(text, 'A roast.') == ('A roast.', 'roast') and len(asked) == 1 and qwen.NOTES['roast'] in asked[0]
    # He can still ask for the jokes to stop.
    for text in ("I'm serious.", 'Stop joking, Figgy.'):
        assert ask(text, 'I am listening.') == ('I am listening.', 'sad') and qwen.NOTES['sad'] in asked[0]
    # Only a bare question is answered first. A story that ends in one is still material.
    assert ask('I have a plan. What do you think?', 'Bold.')[1] == 'roast'
    assert ask('Why is grass green?', 'Chlorophyll.')[1] == 'question'
    # A tool request is not slowed down or told to roast.
    assert ask('is that countdown still going?', 'Ask it.', tools=True)[1] == 'request' and asked[0].endswith(qwen.REQUEST_HINT)
    assert ask("what's a pomodoro?", 'A tomato.', tools=True)[1] == 'question'
    for text in ('Set a timer for five minutes', 'Remind me about the funeral at 9 am'):
        assert ask(text, 'No.', tools=True)[1] is None and asked == [text + qwen.REQUEST_HINT]


def test_plans_and_opinions_are_not_tool_requests():
    from services.comic import qwen
    for text in ("I waved at someone and it wasn't for me. I want to move to another country now.", 'That film was too slow for me.',
                 "I've decided to change. Starting tomorrow, I'll wake up at 5 AM, exercise, read 30 pages, and stop wasting time."):
        assert qwen.intent(text) != 'request', text
    for text in ('Set a timer for me.', 'Can you play something for me?', "I'll nap, wake me in 20 minutes.",
                 "I'm going to cook, clean, and study, so set a timer for an hour."):
        assert qwen.intent(text) == 'request', text


def test_blend_asks_one_question_and_drops_a_leading_wow():
    from services.comic import qwen
    assert qwen.one_question('That is a rare sight for you. Did you get paid? Or were you lost?') == 'That is a rare sight for you. Did you get paid?'
    assert qwen.one_question("Too good for this? The group disagrees.") == "Too good for this? The group disagrees."
    assert qwen.one_question("Nine hours? What's your excuse?") == "Nine hours? What's your excuse?"
    assert qwen.unworn("Wow, that's bold.") == "That's bold." and qwen.unworn('Oh come on, sit down.') == 'Sit down.' and qwen.unworn('Wowed them.') == 'Wowed them.'


def test_the_mean_voice_sends_no_roast_note_but_still_stops_joking_when_asked(monkeypatch):
    import threading
    from types import SimpleNamespace
    from services.comic import qwen
    from services.inference.work import GenerationOptions
    monkeypatch.delenv('FIGGY_COMIC_VOICE', raising=False)
    asked, runtime = [], SimpleNamespace(companion_context=6144, count_tokens=lambda messages: 0)

    def generate(messages, strength, limit, cancel, emit, **_kwargs):
        asked.append(messages[-1].content)
        emit('A plain cut.')
        return SimpleNamespace(stop_reason='end')
    runtime.generate = generate
    for text in ('I skipped the gym again.', "I'm serious, stop joking."):
        qwen.answer(runtime, text, [], (), threading.Event(), lambda _text: None, tools=True, options=GenerationOptions(qwen.TEMPERATURE))
    assert not any(note in asked[0] for note in qwen.NOTES.values()) and 'fucking' not in asked[0]
    assert qwen.NOTES['sad'] in asked[1]


def test_the_mean_voice_starts_again_when_it_recites_a_guest_example(monkeypatch):
    import threading
    from types import SimpleNamespace
    from services.comic import qwen
    monkeypatch.delenv('FIGGY_COMIC_VOICE', raising=False)
    assert [reply.split()[0] for reply in qwen.GUEST_REPLIES] == ['Hi,', 'Good']  # The two about guests, not the first four.
    replies = iter([qwen.GUEST_REPLIES[0].replace('Neha', 'Rahul'), 'Hi, Rahul. He told everyone you were busy.'])
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda messages: 0)
    runtime.generate = lambda *args, **kwargs: args[4](next(replies)) or SimpleNamespace(stop_reason='stop')
    said = []
    qwen.answer(runtime, 'Meet my friend Rahul.', [], (), threading.Event(), said.append, tools=False, options=SimpleNamespace(temperature=.8))
    assert said == ['Hi, Rahul. He told everyone you were busy.']
