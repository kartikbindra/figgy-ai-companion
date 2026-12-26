"""Compare two models blind in the browser. The page never learns which model wrote which reply.

    python -m services.comic.blind write figgy-2b huihui_ai/qwen3-abliterated   # both models answer blind_lines.txt
    python -m services.comic.blind rate                                         # pick the funnier reply, 60 times
    python -m services.comic.blind score                                        # reveal the result
    python -m services.comic.blind targets --round targets                      # test the replies written for training against the 8B's

Every reply and every pick is saved at once, so each step can be stopped and continued. `--round` keeps comparisons apart.
"""
import argparse
import json
import math
import os
from pathlib import Path
import random
import threading
import webbrowser

from . import HOME, qwen
from .review import Handler, Server
from services.inference.work import GenerationOptions

PAGE = Path(__file__).with_name('blind.html')
LINES = Path(__file__).with_name('blind_lines.txt')
CHOICES = {'left', 'right', 'neither', None}


def lines(path=LINES):
    return [line.strip() for line in path.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#')]


def place(name):
    return HOME / 'blind' / f'{name}.json'


def save(path, book):
    path.parent.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix('.tmp')
    draft.write_text(json.dumps(book, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(draft, path)  # A crash part-way through must not lose earlier picks.


def new_book(models, said, seed):
    """Fix the sides before any reply exists. Each model is on the left for half of the lines."""
    if len(set(models)) != 2:
        raise ValueError('Choose two different models.')
    pick = random.Random(seed)
    first = [i % 2 for i in range(len(said))]
    pick.shuffle(first)
    return {'models': list(models), 'pairs': [
        {'line': line, 'left': models[side], 'replies': {}, 'choice': None} for line, side in zip(said, first)]}


def write(book, model, answer, keep):
    """Fill in one model's missing replies. `keep` saves after each one."""
    for pair in book['pairs']:
        if model not in pair['replies']:
            pair['replies'][model] = answer(pair['line'])
            keep()


def ready(book):
    """Pairs worth rating. Two identical replies would only waste a pick."""
    return [(i, pair) for i, pair in enumerate(book['pairs'])
            if len(pair['replies']) == 2 and len(set(pair['replies'].values())) == 2]


def sides(book, pair):
    right = next(model for model in book['models'] if model != pair['left'])
    return pair['left'], right


def tally(book):
    wins, neither, left = dict.fromkeys(book['models'], 0), 0, 0
    for _, pair in ready(book):
        if pair['choice'] is None:
            left += 1
        elif pair['choice'] == 'neither':
            neither += 1
        else:
            wins[sides(book, pair)[pair['choice'] == 'right']] += 1
    return wins, neither, left


def chance(a, b):
    """How often two equally funny models would give a gap at least this large (two-sided sign test)."""
    n = a + b
    return min(1., 2 * sum(math.comb(n, k) for k in range(max(a, b), n + 1)) / 2 ** n) if n else 1.


def target_book(pairs, drafts, seed, count=60):
    """Training would copy the written replies, so first check that he finds them funnier than the 8B's own."""
    good, found = {row['id']: row['good'] for row in pairs}, []
    for row in drafts:
        said = good.get(row['id'])
        # The page shows one line, so replies to a longer exchange would make no sense there.
        if said and not row['history'] and all(' '.join(reply.split()) != said for reply in row['replies']):
            found.append((row['he'], said, random.Random(f"{seed}{row['id']}").choice(row['replies'][:3])))
    found = random.Random(seed).sample(found, min(count, len(found)))
    book = new_book(['written', '8B draft'], [he for he, _, _ in found], seed)
    for pair, (_, said, draft) in zip(book['pairs'], found):
        pair['replies'] = {'written': said, '8B draft': draft.strip().strip('"')}
    return book


class BlindServer(Server):
    def __init__(self, port, path):
        super().__init__(port, path)
        self.RequestHandlerClass = BlindHandler

    def book(self):
        return json.loads(self.path.read_text(encoding='utf-8'))

    def pairs(self):
        with self.lock:
            book = self.book()
        return [{'id': i, 'line': pair['line'], 'left': pair['replies'][sides(book, pair)[0]],
                 'right': pair['replies'][sides(book, pair)[1]], 'choice': pair['choice']} for i, pair in ready(book)]

    def choose(self, identifier, choice):
        with self.lock:
            book = self.book()
            if type(identifier) is not int or identifier not in {i for i, _ in ready(book)}:
                raise KeyError(identifier)
            book['pairs'][identifier]['choice'] = choice
            save(self.path, book)


class BlindHandler(Handler):
    def do_GET(self):
        if not self.local():
            return self.reply(403, {'error': 'Open this page from its own address.'})
        if self.path == '/':
            return self.reply(200, PAGE.read_bytes(), 'text/html')
        if self.path == '/pairs':
            return self.reply(200, self.server.pairs())
        self.reply(404, {'error': 'Not found'})

    def do_POST(self):
        size = int(self.headers.get('Content-Length') or 0)
        if not self.local() or self.headers.get('Content-Type') != 'application/json' or size > 4096:
            return self.refuse(size)
        try:
            body = json.loads(self.rfile.read(size))
            identifier, choice = body['id'], body['choice']
            if self.path != '/choose' or choice not in CHOICES:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.reply(400, {'error': 'Bad request'})
        try:
            self.server.choose(identifier, choice)
        except KeyError:
            return self.reply(404, {'error': 'That pair is not in this round. Reload the page.'})
        except OSError as error:
            return self.reply(500, {'error': f'Not saved: {error.strerror}. Check that the drive has free space.'})
        self.reply(200, {'saved': True})


def ask(model):
    """Answer one line exactly as a fresh chat in the app would, with no memories. `model@friend` picks the voice."""
    model, _, voice = model.partition('@')
    os.environ['FIGGY_COMIC_MODEL'] = model
    os.environ['FIGGY_COMIC_VOICE'] = voice or 'deadpan'
    runtime = qwen.runtime()
    runtime.check_model()
    options = GenerationOptions(qwen.TEMPERATURE, context_window=runtime.companion_context)

    def answer(line):
        reply, calls = qwen.answer(runtime, line, [], (), threading.Event(), lambda _text: None, tools=True, options=options)[:2]
        return f"(Used the {calls[0]['name'].replace('_', ' ')} tool instead of answering.)" if calls else reply
    return answer


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=('write', 'targets', 'rate', 'score'))
    parser.add_argument('models', nargs='*', help='The two models to compare, for write')
    parser.add_argument('--round', default='round1')
    parser.add_argument('--lines', type=Path, default=LINES, help='Lines to answer, for write')
    parser.add_argument('--port', type=int, default=8798)
    parser.add_argument('--no-open', action='store_true', help='Do not open a browser')
    args = parser.parse_args()
    path = place(args.round)
    if args.step == 'write':
        book = json.loads(path.read_text(encoding='utf-8')) if path.exists() else new_book(args.models, lines(args.lines), args.round)
        if args.models and set(args.models) != set(book['models']):
            parser.error(f"{args.round} already compares {' and '.join(book['models'])}. Choose another --round.")
        for model in book['models']:  # One at a time, so both are never loaded together.
            write(book, model, ask(model), lambda: save(path, book))
            print(model, 'is done', flush=True)
        print(len(ready(book)), 'pairs to rate')
        return
    if args.step == 'targets':
        if path.exists():
            parser.error(f'{args.round} already exists. Choose another --round.')
        pairs, drafts = (json.loads((HOME / 'data' / name).read_text(encoding='utf-8')) for name in ('pairs.json', 'drafts.json'))
        book = target_book(pairs, drafts, args.round)
        save(path, book)
        print(len(ready(book)), 'pairs to rate')
        return
    if not path.exists():
        parser.error(f'There is no {args.round} yet. Run the write step first.')
    if args.step == 'score':
        book = json.loads(path.read_text(encoding='utf-8'))
        wins, neither, left = tally(book)
        a, b = wins.values()
        print(*(f'{model}: {count}' for model, count in wins.items()), f'neither: {neither}', f'not rated: {left}', sep='\n')
        print(f'Two equally funny models would differ this much {chance(a, b):.0%} of the time.')
        return
    try:
        server = BlindServer(args.port, path)
    except OSError:
        raise SystemExit(f'Port {args.port} is busy. The page may already be open. Otherwise add --port {args.port + 1}.')
    address = f'http://127.0.0.1:{server.server_port}/'
    print(f'Rating at {address}. Press Ctrl+C to stop.', flush=True)
    if not args.no_open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
