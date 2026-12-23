"""Fine-tune the comedian on two Kaggle T4s. Each GPU holds a full 4-bit copy and they share gradients.

    torchrun --nproc_per_node=2 -m services.comic.tune --data DIR --base DIR --output DIR [--trial]

1. The untouched model scores every human reply as a comeback.
2. Stage one trains on everything that passed cleaning.
3. Stage two trains on the best-scored replies in Figgy's real prompt, with tool requests mixed in.
4. The untouched and trained models answer the same held-out messages for a side-by-side check.
"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import time

import torch
import torch.distributed as dist

from services.comic import corpus, qwen, tool_rows

SHORT = 'You are Figgy, a deadpan dark comedian.\n'
EXAMPLES = [
    ("That's why I trade them in once they hit 24 and get a newer model.", "So you're just about to trade in your Virtual Boy?", 'Yes'),
    ("Is he allowed a sticker on his phone?", "That sticker really makes me want to buy one!", 'No'),
    ("I must be a genius.", "False, it doesn't take intelligence to hate you.", 'Yes'),
    ("What season did you like more?", "You should watch season 4, it was the best one.", 'No'),
    ("I never get it.", "And you never will.", 'Yes'),
    ("They are nerfing it because it is too strong in multiplayer.", "Yeah and then they nerf it in PvE as well, like every game.", 'No'),
    ("Smells like the sea in here.", "I'm sorry, that's my bad.", 'No'),
    ("I could have been a professional footballer.", "And I could have been listening to someone else.", 'Yes')]
SHOTS = ('Judge comebacks for a comedy show. Say Yes only when the reply mocks the person who spoke, uses what they just said against them, '
         'is actually funny, and works for a stranger who knows nothing about the topic. Agreeing, informing, asking politely, talking about '
         'someone else, or needing knowledge of a game, team or show is No.\n\n'
         + ''.join(f'They said: {he}\nReply: {reply}\nVerdict: {verdict}\n\n' for he, reply, verdict in EXAMPLES)
         + 'They said: {he}\nReply: {reply}\nVerdict:')
OPENERS = ["I skipped the gym again, my knee felt weird.", "I failed my driving test.", "You're a rubbish comedian.", "I'm smarter than you.",
           "My girlfriend left me last night.", "I'm finally going to start my diet on Monday.", "I got the job!", "I've been coding for nine hours and nothing works.",
           "What's 13 times 9?", "What's the capital of Australia?", "I bought a guitar.", "I stayed up till 4 watching videos about sleep.",
           "Nobody came to my birthday.", "You know nothing about me.", "I think I'm ready to run a marathon.", "I dropped my phone in the toilet.",
           "My startup idea is Uber for haircuts.", "I'm bored.", "Say something nice about me.", "Your jokes are trash.", "I told her I love her and she said thanks.",
           "I lost 200 dollars on crypto.", "I read one philosophy book and now I get life.", "Shut up, you stupid robot."]


def compact(value):
    # Ollama writes tool schemas as compact JSON in this field order.
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def render(messages, tools=None):
    """Lay out a prompt exactly as the installed model's Ollama template does with thinking off."""
    text, last = '', max(i for i, m in enumerate(messages) if m['role'] == 'user')
    for i, message in enumerate(messages):
        role, content = message['role'], message['content']
        if role == 'system':
            text += '<|im_start|>system\n\n' + content
            if tools:
                listed = ''
                for tool in tools:
                    function = tool['function']
                    spec = function['parameters']
                    listed += '\n{"type": "function", "function": ' + compact(
                        {'name': function['name'], 'description': function['description'],
                         'parameters': {k: spec[k] for k in ('type', 'required', 'properties')}}) + '}'
                text += ('\n\n# Tools\n\nYou may call one or more functions to assist with the user query.\n\nYou are provided with function '
                         'signatures within <tools></tools> XML tags:\n<tools>' + listed + '\n</tools>\n\nFor each function call, return a json '
                         'object with function name and arguments within <tool_call></tool_call> XML tags:\n<tool_call>\n'
                         '{"name": <function-name>, "arguments": <args-json-object>}\n</tool_call>')
            text += '<|im_end|>\n'
        elif role == 'user':
            text += '<|im_start|>user\n' + content + (' /no_think' if i == last else '') + '<|im_end|>\n'
        else:
            text += '<|im_start|>assistant\n' + content + '<|im_end|>\n'
    return text + '<|im_start|>assistant\n<think>\n\n</think>\n\n'


def chat(system, history, he, tools=False):
    turns = [{'role': 'user' if i % 2 == 0 else 'assistant', 'content': t} for i, t in enumerate(history)]
    he += qwen.HINTS.get(qwen.intent(he), '') if tools else ''
    return render([{'role': 'system', 'content': system}, *turns, {'role': 'user', 'content': he}], qwen.TOOLS if tools else None)


def broad(row):
    return chat(SHORT + qwen.MODES[row['mode']], row['history'], row['he']), row['reply']


def full(row, tools=False):
    return chat(qwen.persona(row['mode']) + (qwen.TOOL_RULES if tools else ''), row['history'], row['he'], tools), row['reply']


def tool_example(request, name, arguments):
    call = '<tool_call>\n{"name": "%s", "arguments": %s}\n</tool_call>' % (name, json.dumps(arguments, ensure_ascii=False))
    return chat(qwen.persona('normal') + qwen.TOOL_RULES, [], request, True), call


def read(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines()]


def pack(rows, budget, seed):
    """Group similar lengths into padded batches of at most `budget` tokens, then shuffle the batches."""
    order = sorted(range(len(rows)), key=lambda i: (len(rows[i][0]), random.Random(f'{seed}{i}').random()))
    batches, current = [], []
    for i in order:
        if current and len(rows[i][0]) * (len(current) + 1) > budget:
            batches.append(current)
            current = []
        current.append(i)
    if current:
        batches.append(current)
    random.Random(seed).shuffle(batches)
    return batches


class Tuner:
    def __init__(self, args):
        from peft import LoraConfig, get_peft_model
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        self.args, self.rank, self.world = args, dist.get_rank(), dist.get_world_size()
        self.device = torch.device('cuda', int(os.environ['LOCAL_RANK']))
        torch.cuda.set_device(self.device)
        self.started = time.monotonic()
        self.tokenizer = AutoTokenizer.from_pretrained(args.base)
        self.pad = self.tokenizer.convert_tokens_to_ids('<|endoftext|>')
        self.end = self.tokenizer.convert_tokens_to_ids('<|im_end|>')
        config = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True,
                                    bnb_4bit_compute_dtype=torch.float16)
        model = AutoModelForCausalLM.from_pretrained(args.base, quantization_config=config, device_map={'': self.device.index},
                                                     dtype=torch.float16, attn_implementation='sdpa', low_cpu_mem_usage=True)
        model.config.use_cache = False
        torch.manual_seed(7)  # both copies must start from the same adapter
        self.model = get_peft_model(model, LoraConfig(r=16, lora_alpha=16, lora_dropout=0., bias='none', task_type='CAUSAL_LM',
                                                      target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']))
        self.core = self.model.get_base_model()
        self.params = [p for p in self.model.parameters() if p.requires_grad]
        self.say(f'{sum(p.numel() for p in self.params):,} trainable weights')

    def say(self, *text):
        if self.rank == 0:
            print(f'[{(time.monotonic() - self.started) / 60:6.1f} min]', *text, flush=True)

    def checkpointing(self, on):
        if on:
            self.model.gradient_checkpointing_enable({'use_reentrant': False})
        else:
            self.model.gradient_checkpointing_disable()

    def encode(self, pairs):
        prompts = self.tokenizer([p for p, _ in pairs], add_special_tokens=False)['input_ids']
        replies = self.tokenizer([r for _, r in pairs], add_special_tokens=False)['input_ids']
        return [(p + r + [self.end], len(p)) for p, r in zip(prompts, replies)]

    def tensors(self, rows):
        width = max(len(ids) for ids, _ in rows)
        ids = torch.full((len(rows), width), self.pad)
        attend = torch.zeros((len(rows), width), dtype=torch.long)
        learn = torch.zeros((len(rows), width), dtype=torch.bool)
        for i, (row, start) in enumerate(rows):
            ids[i, :len(row)] = torch.tensor(row)
            attend[i, :len(row)] = 1
            learn[i, start:len(row)] = True  # only the reply is graded
        return ids.to(self.device), attend.to(self.device), learn.to(self.device)

    def loss(self, rows):
        """Return summed loss over reply tokens and their count. Vocabulary scores are made only for those tokens."""
        ids, attend, learn = self.tensors(rows)
        with torch.autocast('cuda', torch.float16):
            hidden = self.core.model(input_ids=ids, attention_mask=attend, use_cache=False).last_hidden_state
            picked = hidden[:, :-1][learn[:, 1:]]
            logits = self.core.lm_head(picked)
        targets = ids[:, 1:][learn[:, 1:]]
        return torch.nn.functional.cross_entropy(logits.float(), targets, reduction='sum'), len(targets)

    @torch.no_grad()
    def evaluate(self, rows):
        total = torch.zeros(2, device=self.device, dtype=torch.float64)
        for batch in pack(rows, 3000, 0)[self.rank::self.world]:
            value, count = self.loss([rows[i] for i in batch])
            total += torch.tensor([value.item(), count], device=self.device, dtype=torch.float64)
        dist.all_reduce(total)
        return (total[0] / total[1]).item()

    def step(self, value, optimizer, scaler):
        """Add up both GPUs' gradients and update the adapter once."""
        scaler.scale(value).backward()
        flat = torch.cat([p.grad.view(-1) for p in self.params])
        dist.all_reduce(flat)
        offset = 0
        for p in self.params:
            p.grad.copy_(flat[offset:offset + p.numel()].view_as(p))
            offset += p.numel()
        scaler.unscale_(optimizer)
        torch.nn.utils.clip_grad_norm_(self.params, 1.)
        scaler.step(optimizer)
        scaler.update()
        optimizer.zero_grad(set_to_none=True)

    def fit(self, name, rows, rate, budget, epochs=1, stop=None, most=None):
        batches = [b for epoch in range(epochs) for b in pack(rows, budget, f'{name}{epoch}')]
        batches = batches[:len(batches) // self.world * self.world]
        steps = len(batches) // self.world
        steps = min(steps, most or steps)
        optimizer = torch.optim.AdamW(self.params, lr=rate, weight_decay=0.)
        scaler = torch.amp.GradScaler('cuda', init_scale=1024.)
        warm = max(1, min(50, steps // 20))
        began, seen, running, done = time.monotonic(), 0, [], 0
        torch.cuda.reset_peak_memory_stats()
        self.say(f'{name}: {len(rows):,} rows, {steps:,} steps')
        for step in range(steps):
            for group in optimizer.param_groups:
                group['lr'] = rate * (min(1., (step + 1) / warm) * (.1 + .9 * .5 * (1 + math.cos(math.pi * step / steps))))
            batch = [rows[i] for i in batches[step * self.world + self.rank]]
            value, count = self.loss(batch)
            stats = torch.tensor([value.item(), count, sum(len(r[0]) for r in batch)], device=self.device, dtype=torch.float64)
            dist.all_reduce(stats)
            # Divide by the reply tokens on both GPUs, so summing gradients gives the true average.
            self.step(value / stats[1].item(), optimizer, scaler)
            seen += int(stats[2].item())
            running.append((stats[0] / stats[1]).item())
            done = step + 1
            if done % 50 == 0 or done == steps:
                spent = time.monotonic() - began
                recent = running[-50:]
                self.say(f'{name} {done}/{steps} loss {sum(recent) / len(recent):.3f} {seen / spent:.0f} tokens/s '
                         f'peak {torch.cuda.max_memory_allocated() / 2**30:.1f} GB, {spent / done * (steps - done) / 60:.0f} min left')
            if done % 300 == 0:
                self.save('adapter-latest')
            if stop and done % 10 == 0:
                late = torch.tensor([time.monotonic() - self.started > stop * 60], device=self.device, dtype=torch.int)
                dist.all_reduce(late, dist.ReduceOp.MAX)
                if late.item():
                    self.say(f'{name}: stopped at the time limit after {done}/{steps} steps')
                    break
        return {'steps': done, 'planned': steps, 'tokens_per_second': seen / (time.monotonic() - began),
                'peak_gb': torch.cuda.max_memory_allocated() / 2**30, 'final_loss': sum(running[-50:]) / len(running[-50:])}

    @torch.no_grad()
    def judge(self, rows, question=SHOTS, layers=(), probe=None):
        """Score = how much the untouched model prefers Yes to No, or what a trained probe says.

        With `layers`, also return what the model was thinking at the end of each row, for training a probe."""
        yes, no = (self.tokenizer.encode(w, add_special_tokens=False)[0] for w in ('Yes', 'No'))
        prompts = [render([{'role': 'user', 'content': question.replace('{he}', r['he']).replace('{reply}', r['reply'])}]) for r in rows]
        encoded = [(ids, 0) for ids in self.tokenizer(prompts, add_special_tokens=False)['input_ids']]
        scores = torch.zeros(len(rows), device=self.device)
        thoughts = {n: torch.zeros(len(rows), self.core.config.hidden_size, device=self.device) for n in layers}
        began = time.monotonic()
        batches = pack(encoded, 8000, 0)[self.rank::self.world]
        for n, batch in enumerate(batches, 1):
            ids, attend, _ = self.tensors([encoded[i] for i in batch])
            with torch.autocast('cuda', torch.float16):
                output = self.core.model(input_ids=ids, attention_mask=attend, use_cache=False, output_hidden_states=bool(layers or probe))
                last = torch.arange(len(batch), device=self.device), attend.sum(1) - 1
                logits = self.core.lm_head(output.last_hidden_state[last]).float()
            where = torch.tensor(batch, device=self.device)
            scores[where] = logits[:, yes] - logits[:, no]
            for layer in layers:
                thoughts[layer][where] = output.hidden_states[layer][last].float()
            if probe:
                scores[where] = apply(probe, output.hidden_states[probe['layer']][last].float())
            if n % 100 == 0:
                self.say(f'judge {n}/{len(batches)}, {(time.monotonic() - began) / n * (len(batches) - n) / 60:.0f} min left')
        dist.all_reduce(scores)
        for value in thoughts.values():
            dist.all_reduce(value)
        return (scores.tolist(), thoughts) if layers else scores.tolist()

    @torch.no_grad()
    def write(self, prompts, greedy=False, most=70, heat=qwen.TEMPERATURE):
        """Answer prompts on both GPUs and return the replies in order."""
        mine = {}
        order = sorted(range(len(prompts)), key=lambda i: len(prompts[i]))[self.rank::self.world]
        size = 4 if greedy else 12
        for at in range(0, len(order), size):
            part = order[at:at + size]
            encoded = self.tokenizer([prompts[i] for i in part], add_special_tokens=False)['input_ids']
            width = max(map(len, encoded))
            ids = torch.tensor([[self.pad] * (width - len(e)) + e for e in encoded], device=self.device)
            attend = torch.tensor([[0] * (width - len(e)) + [1] * len(e) for e in encoded], device=self.device)
            how = {'do_sample': False, 'temperature': None, 'top_p': None, 'top_k': None} if greedy else {
                'do_sample': True, 'temperature': heat, 'top_p': qwen.SAMPLING['top_p'], 'top_k': qwen.SAMPLING['top_k']}
            with torch.autocast('cuda', torch.float16):
                out = self.model.generate(input_ids=ids, attention_mask=attend, max_new_tokens=most, use_cache=True,
                                          eos_token_id=self.end, pad_token_id=self.pad, **how)
            for i, text in zip(part, self.tokenizer.batch_decode(out[:, width:], skip_special_tokens=True)):
                mine[i] = text.strip()
        gathered = [None] * self.world
        dist.all_gather_object(gathered, mine)
        merged = {k: v for part in gathered for k, v in part.items()}
        return [merged[i] for i in range(len(prompts))]

    def save(self, name):
        if self.rank == 0:
            from safetensors.torch import save_file
            path = self.args.output / name
            self.model.save_pretrained(path)
            from safetensors.torch import load_file
            weights = {k: v.half().contiguous() for k, v in load_file(path / 'adapter_model.safetensors').items()}
            save_file(weights, path / 'adapter_model.safetensors', metadata={'format': 'pt'})
        dist.barrier()

    def dump(self, name, value):
        if self.rank == 0:
            (self.args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding='utf-8')


def second_stage(rows, scores, written, best):
    """The best human replies in Figgy's real prompt, a share of them beside the tool list, plus tool requests."""
    ranked = sorted(zip(scores, range(len(rows))), reverse=True)
    chosen, taken = [], {}
    limits = {('reddit', 'normal'): .6, ('reddit', 'trash talk'): .15, ('cs2', 'normal'): .05, ('cs2', 'trash talk'): .2}
    for _, i in ranked:
        kind = (rows[i]['source'], rows[i]['mode'])
        if taken.get(kind, 0) < best * limits[kind]:
            taken[kind] = taken.get(kind, 0) + 1
            chosen.append(rows[i])
    random.Random(5).shuffle(chosen)
    beside = min(500, len(chosen) // 4)
    pairs = [full(r, tools=i < beside) for i, r in enumerate(chosen)]
    pairs += [full(r, tools=t) for r in written for t in (False, True)]
    pairs += [tool_example(*r) for r in tool_rows.rows()]
    return pairs, chosen, {'/'.join(k): v for k, v in taken.items()}


def ridge(x, y, strength):
    middle, spread = x.mean(0), x.std(0) + 1e-3
    z = (x - middle) / spread
    weights = z.T @ torch.linalg.solve(z @ z.T + strength * z.shape[1] * torch.eye(len(z), device=z.device), y - y.mean())
    return {'middle': middle, 'spread': spread, 'weights': weights}


def apply(probe, x):
    return ((x - probe['middle']) / probe['spread']) @ probe['weights']


def train_probe(thoughts, good):
    """Learn what a good comeback looks like from labelled rows. Every score reported here is on rows left out of that fit."""
    y = torch.tensor(good, dtype=torch.float32, device=next(iter(thoughts.values())).device)
    order = torch.tensor(random.Random(9).sample(range(len(good)), len(good)), device=y.device)
    best = None
    for layer, x in thoughts.items():
        for strength in (.03, .1, .3, 1., 3., 10.):
            out = torch.zeros(len(good), device=y.device)
            for fold in range(8):
                test = order[fold::8]
                keep = torch.ones(len(good), dtype=torch.bool, device=y.device)
                keep[test] = False
                out[test] = apply(ridge(x[keep], y[keep], strength), x[test])
            score = ranking(out.tolist(), good)
            if best is None or score > best[0]:
                best = score, layer, strength, out.tolist()
    score, layer, strength, out = best
    return dict(ridge(thoughts[layer], y, strength), layer=layer), {'left-out score': round(score, 3), 'layer': layer, 'strength': strength}, out


def ranking(scores, good):
    """Chance that a good reply outranks a bad one. 0.5 is a coin toss."""
    wins = [(a > b) + .5 * (a == b) for a, g in zip(scores, good) if g for b, h in zip(scores, good) if not h]
    return sum(wins) / len(wins)


def load(path):
    return [row for row in map(corpus.refresh, read(path)) if row]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--written', type=Path, required=True)
    parser.add_argument('--checks', type=Path, required=True)
    parser.add_argument('--labels', type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--best', type=int, default=4000)
    parser.add_argument('--stop', type=float, default=330, help='Minutes after which stage one stops')
    parser.add_argument('--trial', action='store_true')
    parser.add_argument('--picks', action='store_true', help='Stop after choosing the best replies')
    args = parser.parse_args()
    dist.init_process_group('nccl')
    if dist.get_rank() == 0:
        args.output.mkdir(parents=True, exist_ok=True)
    tuner = Tuner(args)
    train, held = load(args.data / 'train.jsonl'), load(args.data / 'held_out.jsonl')
    labels = json.loads(args.labels.read_text(encoding='utf-8'))
    written, checks = read(args.written), json.loads(args.checks.read_text(encoding='utf-8'))
    if args.trial:
        pick = random.Random(1)
        train = pick.sample(train, min(6000, len(train)))
        args.best = 400
    report = {'rows': len(train), 'comeback candidates': sum(r['best'] for r in train), 'trial': args.trial}

    tuner.model.eval()
    with tuner.model.disable_adapter():
        good = [r['good'] for r in labels]
        judged, thoughts = tuner.judge(labels, layers=(14, 18, 22, 26, 30, 36))
        probe, how, left_out = train_probe(thoughts, good)
        report['judging'] = {'labelled rows': len(good), 'worked examples': round(ranking(judged, good), 3), 'probe': how}
        tuner.say('judging', report['judging'])
        tuner.dump('judge.json', [dict(r, probe=p, asked=a) for r, p, a in zip(labels, left_out, judged)])
        if how['left-out score'] < report['judging']['worked examples']:
            probe = None
        # Scoring costs GPU time, so only replies that already look like comebacks are judged. Stage one still uses every row.
        pool = [r for r in train if r['best']]
        scores = tuner.judge(pool, probe=probe)
        held = [r for r in held if r['best']]
        held_scores = tuner.judge(held, probe=probe)
    tuner.dump('scores.json', [[round(s, 3), r['source'], r['mode'], r['best'], r['he'], r['reply']] for s, r in
                               sorted(zip(scores, pool), key=lambda x: -x[0])[::max(1, len(pool) // 600)]])
    second, chosen, report['stage two sources'] = second_stage(pool, scores, written, args.best)
    tuner.dump('chosen.json', random.Random(2).sample(chosen, min(150, len(chosen))))
    if args.picks:
        tuner.dump('report.json', report)
        tuner.say('finished picking', json.dumps(report))
        dist.destroy_process_group()
        return
    top_held = [r for _, r in sorted(zip(held_scores, held), key=lambda x: -x[0])][:300]
    held_rows = tuner.encode([full(r) for r in top_held])
    report['held-out loss before'] = tuner.evaluate(held_rows)
    tuner.say('held-out loss before', report['held-out loss before'])

    # Half of the match chat is too garbled to imitate, so stage one takes only its better half.
    match = sorted(s for s, r in zip(scores, pool) if r['source'] == 'cs2')
    garbled = {id(r) for s, r in zip(scores, pool) if r['source'] == 'cs2' and s < match[len(match) // 2]}
    train = [r for r in train if id(r) not in garbled]
    report['stage one rows'] = len(train)
    one, two = tuner.encode([broad(r) for r in train]), tuner.encode(second)
    report['tokens'] = {'stage one': sum(len(r[0]) for r in one), 'stage two': sum(len(r[0]) for r in two)}
    tuner.say('tokens', report['tokens'])
    tuner.model.train()
    if args.trial:
        for budget in (3000, 6000):
            tuner.checkpointing(True)
            report[f'stage one, {budget} tokens'] = tuner.fit(f'{budget} tokens', one, 1e-4, budget, most=30)
    tuner.checkpointing(True)
    if not args.trial:
        report['stage one'] = tuner.fit('stage one', one, 1e-4, 5000, stop=args.stop)
        tuner.save('adapter-stage-one')
        tuner.model.eval()
        report['held-out loss after stage one'] = tuner.evaluate(held_rows)
        tuner.say('held-out loss', report['held-out loss after stage one'])
        tuner.model.train()
    report['stage two'] = tuner.fit('stage two', two, 5e-5, 5000, epochs=1 if args.trial else 2, most=40 if args.trial else None)
    tuner.save('adapter')
    tuner.dump('report.json', report)
    tuner.model.eval()
    report['held-out loss after'] = tuner.evaluate(held_rows)
    tuner.say('held-out loss after', report['held-out loss after'])

    tuner.checkpointing(False)
    normal = [r for r in top_held if r['mode'] == 'normal'][:30]
    rude = [r for r in top_held if r['mode'] != 'normal'][:20]
    asks = ([('normal', r['he'], r['reply'], r['history']) for r in normal] + [('trash talk', r['he'], r['reply'], r['history']) for r in rude]
            + [(m, line, '', []) for line in OPENERS for m in qwen.MODES])
    prompts = [chat(qwen.persona(m), history, he) for m, he, _, history in asks]
    requests = [chat(qwen.persona('normal') + qwen.TOOL_RULES, [], text, True) for text in checks]
    after = tuner.write(prompts), tuner.write(requests, greedy=True)
    with tuner.model.disable_adapter():
        before = tuner.write(prompts), tuner.write(requests, greedy=True)
    tuner.dump('replies.json', [dict(mode=m, he=he, human=human, before=b, after=a, history=h)
                                for (m, he, human, h), b, a in zip(asks, before[0], after[0])])
    tuner.dump('tools.json', [dict(text=t, before=b, after=a) for t, b, a in zip(checks, before[1], after[1])])
    tuner.dump('report.json', report)
    tuner.say('finished', json.dumps(report))
    dist.destroy_process_group()


if __name__ == '__main__':
    main()
