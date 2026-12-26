"""Training on the written humor set must use the app's own prompts, and must not cost Figgy his tools."""
import threading
import time
from types import SimpleNamespace

import pytest

from services.comic import humor_set, humor_train, qwen

pytest.importorskip('torch')


def test_training_prompt_is_the_one_the_app_sends(monkeypatch):
    from services.comic import tune
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'roast')  # The voice this data was written for.
    sent = []

    class Runtime(humor_train.Runtime):
        def generate(self, messages, strength, limit, cancel, emit, **options):
            sent.append((messages, options.get('tools')))
            emit('calm' if limit < 20 else 'A joke.')
            return SimpleNamespace(stop_reason='stop')

    row = {'history': ['I bought a kite.', 'For the wind or the attention?'], 'he': 'It got stuck in a tree.'}
    turns = [{'status': 'complete', 'request': {'prompt': row['history'][0]}, 'outputs': {'reply': row['history'][1]}}]
    qwen.answer(Runtime(), row['he'], turns, (), threading.Event(), lambda text: None, tools=True, options=SimpleNamespace(temperature=.8))
    laid_out = [tune.render([{'role': m.role, 'content': m.content} for m in messages], tools) for messages, tools in sent]
    assert laid_out == [humor_train.prompt(row, humor_train.note(row['he']))]


def test_each_kind_of_record_gets_its_own_note():
    base = {'history': []}
    calls = humor_train.examples(dict(base, style='tool', he='set a timer for four minutes', tool='timer', arguments={'action': 'start'}))
    assert len(calls) == humor_train.REPEATS and len(set(calls)) == 1
    assert calls[0][1] == '<tool_call>\n{"name": "timer", "arguments": {"action": "start"}}\n</tool_call>' and qwen.REQUEST_HINT in calls[0][0]
    [(asked, _)] = humor_train.examples(dict(base, style='question', he='What is the capital of Peru?', reply='Lima.'))
    assert qwen.NOTES['question'] in asked


def test_only_sworn_jokes_answer_the_request_to_swear():
    assert humor_train.SWEAR in qwen.NOTES['roast']
    row = {'history': [], 'style': 'roast', 'he': 'I bought a kite.'}
    [(sworn, _)], [(clean, _)] = (humor_train.examples(dict(row, reply=r)) for r in ('Fucking adorable.', 'Adorable.'))
    assert qwen.NOTES['roast'] in sworn and humor_train.SWEAR not in clean and 'Tear into him' in clean


def test_kind_replies_are_left_out_and_older_tool_requests_added():
    rows = humor_train.chosen([{'id': 1, 'style': 'serious'}, {'id': 2, 'style': 'roast'}])
    assert [r['id'] for r in rows if r['style'] != 'tool'] == [2] and sum(r['style'] == 'tool' for r in rows) > 100


def tiny():
    import torch
    from transformers import Qwen3Config, Qwen3ForCausalLM
    torch.manual_seed(1)
    return Qwen3ForCausalLM(Qwen3Config(vocab_size=99, hidden_size=32, intermediate_size=48, num_hidden_layers=3, num_attention_heads=4,
                                        num_key_value_heads=2, head_dim=8, attn_implementation='sdpa')).eval()


def test_sharing_the_opening_gives_the_same_loss_and_gradients():
    import torch
    pick = __import__('random').Random(4)
    opening = [pick.randrange(99) for _ in range(20)]
    rows = [(opening + [n] + [pick.randrange(99) for _ in range(pick.randint(6, 15))], 24) for n in range(5)]
    assert humor_train.shared(rows) == 20
    core = tiny()
    together, count = humor_train.packed_loss(core, rows, 20, 'cpu')
    together.backward()
    grads = [p.grad.clone() for p in core.parameters()]
    core.zero_grad()
    alone = sum(torch.nn.functional.cross_entropy(core(torch.tensor([ids])).logits[0, start - 1:-1], torch.tensor(ids[start:]), reduction='sum') for ids, start in rows)
    alone.backward()
    assert count == sum(len(ids) - start for ids, start in rows) and torch.isclose(together, alone, rtol=1e-4)
    assert all(torch.allclose(a, p.grad, atol=1e-3) for a, p in zip(grads, core.parameters()))


def test_the_steering_push_is_added_and_taken_away():
    import torch
    core, ids = tiny(), torch.tensor([[1, 2, 3]])
    before = core(ids).logits
    with humor_train.steered(core, {'layer': 1, 'strength': 1.0, 'vector': [.5] * 32}):
        assert not torch.allclose(core(ids).logits, before)
    assert torch.equal(core(ids).logits, before)


def test_every_style_is_held_back_without_overlap():
    rows = [{'id': n, 'style': style} for n, style in enumerate(['roast'] * 100 + ['tool'] * 40)]
    train, held = humor_train.split(rows)
    assert len(train) + len(held) == 140 and [r['style'] for r in held].count('roast') == 5 and [r['style'] for r in held].count('tool') == 2


def test_trial_lines_are_kept_out_of_training():
    lines = humor_train.lines()
    assert {t['kind'] for t in lines} == {'roast', 'trash talk', 'dark humor', 'chat', 'question', 'serious'}
    assert all(len(t['history']) % 2 == 0 for t in lines)
    kept = humor_set.reserved()
    assert all(set(humor_set.words(t['he'])) in kept for t in lines)


def test_each_finished_pass_is_reported(monkeypatch):
    import torch
    from services.comic import tune
    monkeypatch.setattr(torch.cuda, 'reset_peak_memory_stats', lambda: None)
    monkeypatch.setattr(torch.cuda, 'max_memory_allocated', lambda: 0)
    monkeypatch.setattr(tune.dist, 'all_reduce', lambda *a: None)

    class Fake(tune.Tuner):
        def __init__(self):
            self.rank, self.world, self.device, self.started, self.steps = 0, 2, torch.device('cpu'), 0., 0
            self.model, self.params = torch.nn.Linear(1, 1), [torch.nn.Parameter(torch.zeros(1))]

        def checkpointing(self, on):
            pass

        def loss(self, rows):
            assert self.model.training
            return torch.tensor(1.), 1

        def step(self, *args):
            time.sleep(.001)  # The speed report divides by the time taken.
            self.steps += 1

        def after(self, epoch):
            assert not self.model.training
            self.found.append((epoch, self.steps))

    fake = Fake()
    fake.found = []
    fake.model.train()
    fake.fit('x', [(list(range(10)), 5)] * 25, 1e-4, 20, epochs=3, after=fake.after)
    assert [epoch for epoch, _ in fake.found] == [1, 2, 3] and fake.found[-1][1] == fake.steps


def learner(monkeypatch, world=1, rank=0):
    """The real training loop on a tiny model, without a GPU."""
    import torch
    from services.comic import tune
    monkeypatch.setattr(torch.cuda, 'reset_peak_memory_stats', lambda: None)
    monkeypatch.setattr(torch.cuda, 'max_memory_allocated', lambda: 0)
    monkeypatch.setattr(tune.dist, 'all_reduce', lambda *a: None)

    class Small(tune.Tuner):
        def __init__(self):
            self.rank, self.world, self.device, self.started = rank, world, torch.device('cpu'), 0.
            self.model = self.core = tiny().train()
            self.params, self.finished, self.steps, self.cut = list(self.model.parameters()), [], 0, None

        def checkpointing(self, on):
            pass

        def loss(self, rows):
            return humor_train.packed_loss(self.core, rows, 4, 'cpu')

        def step(self, *args):
            if self.steps == self.cut:
                raise KeyboardInterrupt
            super().step(*args)
            self.steps += 1

    return Small()


def rows():
    pick = __import__('random').Random(2)
    return [([1, 2, 3, 4] + [pick.randrange(99) for _ in range(12)], 9) for _ in range(40)]


@pytest.mark.parametrize('cut', [1, 7, 12])  # before the first save, inside a pass, and in the last pass
def test_a_stopped_run_continues_to_the_same_result(monkeypatch, tmp_path, cut):
    import torch
    from services.comic import tune
    how = dict(rate=1e-2, budget=50, epochs=3, share=2, every=2)
    whole = learner(monkeypatch)
    report = whole.fit('x', rows(), after=whole.finished.append, **how)
    assert report['steps'] == report['planned'] > cut and whole.finished == [1, 2, 3]

    first = learner(monkeypatch)
    first.cut = cut
    with pytest.raises(KeyboardInterrupt):
        first.fit('x', rows(), after=first.finished.append, progress=tune.Progress(tmp_path), **how)
    kept = (tune.Progress(tmp_path).load() or {'done': 0})['done']
    assert cut - 2 < kept <= cut
    second = learner(monkeypatch)
    again = second.fit('x', rows(), after=second.finished.append, progress=tune.Progress(tmp_path), **how)
    assert second.steps == report['steps'] - kept and again['final_loss'] == pytest.approx(report['final_loss'], abs=1e-6)
    assert sorted({*first.finished, *second.finished}) == [1, 2, 3]
    assert all(torch.allclose(a, b, atol=1e-6) for a, b in zip(whole.params, second.params))
    # Starting a finished run once more trains nothing.
    third = learner(monkeypatch)
    third.fit('x', rows(), after=third.finished.append, progress=tune.Progress(tmp_path), **how)
    assert third.steps == 0 and third.finished == [3]
    with pytest.raises(ValueError):
        learner(monkeypatch).fit('x', rows()[1:], after=print, progress=tune.Progress(tmp_path), **how)


def test_a_save_cut_off_halfway_leaves_the_one_before(tmp_path):
    from services.comic import tune
    progress = tune.Progress(tmp_path)
    assert progress.load() is None
    for done in (2, 4, 6):
        progress.save({'done': done})
    newest = tmp_path / 'progress-0.pt'
    newest.write_bytes(newest.read_bytes()[:-20])
    again = tune.Progress(tmp_path)
    assert again.load() == {'done': 4}
    again.save({'done': 5})  # over the broken copy, never over the good one
    assert tune.Progress(tmp_path).load() == {'done': 5} and len(list(tmp_path.glob('*.pt'))) == 2


def test_one_gpu_with_a_share_of_two_takes_the_steps_of_two_gpus(monkeypatch):
    import torch
    one = learner(monkeypatch)
    one.fit('x', rows(), 1e-2, 50, share=2)
    # Two GPUs, taking turns: each finds its own gradient, and the sum is what both apply.
    from services.comic import tune
    pair, threads, meet, shared = [learner(monkeypatch, 2, rank) for rank in (0, 1)], [], threading.Barrier(2), {}

    def add_up(value, *_):
        me = int(threading.current_thread().name)
        shared[me] = value.clone()
        meet.wait()
        total = shared[0] + shared[1]
        meet.wait()
        value.copy_(total)

    monkeypatch.setattr(tune.dist, 'all_reduce', add_up)
    for rank, tuner in enumerate(pair):
        threads.append(threading.Thread(target=tuner.fit, args=('x', rows(), 1e-2, 50), name=str(rank)))
        threads[-1].start()
    for thread in threads:
        thread.join(60)
    assert one.steps == pair[0].steps == pair[1].steps > 5
    assert all(torch.allclose(a, b, atol=1e-5) for a, b in zip(one.params, pair[0].params))


def test_the_colab_notebook_runs_on_one_gpu_and_keeps_his_name_out(tmp_path, monkeypatch):
    import ast
    import json
    from services.comic import kaggle
    monkeypatch.setattr(kaggle, 'HOME', tmp_path)
    kaggle.colab({'a.py': 'x = 1'})
    [path] = (tmp_path / 'colab').glob('*.ipynb')
    book = json.loads(path.read_text(encoding='utf-8'))
    code = [cell['source'] for cell in book['cells'] if cell['cell_type'] == 'code']
    for text in code:
        ast.parse(text)
    assert '--nproc_per_node=1' in code[2] and '"--share", "2", "--resume"' in code[2] and 'kaggle' not in ''.join(code)
    assert 'Kartik' not in path.read_text(encoding='utf-8') and book['metadata']['accelerator'] == 'GPU'
