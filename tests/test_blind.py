import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from services.comic import blind, qwen
from services.personality.crisis import is_crisis


def rated(count=6):
    book = blind.new_book(['small', 'large'], [f'line {i}' for i in range(count)], 'seed')
    for model in book['models']:
        blind.write(book, model, lambda line, model=model: f'{model} on {line}', lambda: None)
    return book


def test_lines_are_new_plain_chat():
    said = blind.lines()
    trained = Path(blind.__file__).with_name('lines.txt').read_text(encoding='utf-8')
    assert len(said) == len(set(said)) == 60
    assert not [line for line in said if line in trained or is_crisis(line) or qwen.intent(line) == 'request']


def test_each_model_is_on_the_left_half_the_time():
    book = blind.new_book(['small', 'large'], blind.lines(), 'round1')
    assert [pair['left'] for pair in book['pairs']].count('small') == 30
    with pytest.raises(ValueError):
        blind.new_book(['same', 'same'], ['line'], 'round1')


def test_writing_continues_where_it_stopped():
    book, asked, saved = rated(), [], []
    del book['pairs'][2]['replies']['small']
    blind.write(book, 'small', lambda line: asked.append(line) or 'again', lambda: saved.append(1))
    assert asked == ['line 2'] and saved == [1]


def test_tally_credits_the_model_behind_each_side():
    book = rated()
    for pair in book['pairs'][:3]:
        pair['choice'] = 'left' if pair['left'] == 'small' else 'right'
    book['pairs'][3]['choice'] = 'right' if book['pairs'][3]['left'] == 'small' else 'left'
    book['pairs'][4]['choice'] = 'neither'
    assert blind.tally(book) == ({'small': 3, 'large': 1}, 1, 1)
    book['pairs'][5]['replies'] = {'small': 'same', 'large': 'same'}
    assert blind.tally(book)[2] == 0


def test_chance():
    assert blind.chance(0, 0) == blind.chance(5, 5) == 1
    assert blind.chance(37, 23) == pytest.approx(.0925, abs=.001)
    assert blind.chance(39, 21) < .05


def test_page_hides_the_models_and_saves_each_pick(tmp_path):
    path = tmp_path / 'round.json'
    blind.save(path, rated())
    server = blind.BlindServer(0, path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = f'http://127.0.0.1:{server.server_port}'

    def choose(body, **headers):
        request = Request(home + '/choose', json.dumps(body).encode(), {'Content-Type': 'application/json', **headers})
        return json.load(urlopen(request, timeout=5))

    try:
        book = json.loads(path.read_text(encoding='utf-8'))
        for i, pair in enumerate(book['pairs']):
            pair['replies'] = {'small': f'joke a{i}', 'large': f'joke b{i}'}
        blind.save(path, book)
        sent = urlopen(home + '/pairs', timeout=5).read().decode()
        assert 'small' not in sent and 'large' not in sent
        assert choose({'id': 0, 'choice': 'left'}) == {'saved': True}
        assert json.loads(path.read_text(encoding='utf-8'))['pairs'][0]['choice'] == 'left'
        assert choose({'id': 0, 'choice': None}) == {'saved': True}
        for body, headers, status in (({'id': 99, 'choice': 'left'}, {}, 404), ({'id': 0, 'choice': 'small'}, {}, 400),
                                      ({'id': 0, 'choice': 'left'}, {'Origin': 'http://example.com'}, 403)):
            with pytest.raises(HTTPError) as error:
                choose(body, **headers)
            assert error.value.code == status
        assert json.loads(path.read_text(encoding='utf-8'))['pairs'][0]['choice'] is None
    finally:
        server.shutdown()
        server.server_close()
