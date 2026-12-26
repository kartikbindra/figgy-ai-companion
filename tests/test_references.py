"""Offline checks for the comedian's references. No network or model."""
import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from services.comic import notes, qwen, references, trending

NOW = 1_800_000_000
COLLECTION = references.NOTES
# The real collection belongs to the user, who may change any line of it.
FIXED = '''# --- Films
rent, landlord | Hera Pheri (2000 film) | broke tenants keep dodging the rent they owe Baburao
goa | Dil Chahta Hai (2001 film) | three friends actually take the Goa trip
#removed rent | Old Film | nobody should see this one
# --- Life
traffic, stuck in traffic | Silk Board junction, Bengaluru | a traffic jam so famous that it is a national joke
~finally | Royal Challengers Bengaluru | they won their first title in the eighteenth season
marriage, married | Indian Matchmaking (series) | every client is told to adjust and compromise
gym, membership | Indian gyms in January | full in the first week and empty by March
'''


@pytest.fixture(autouse=True)
def own_file(tmp_path, monkeypatch):
    for module in (references, trending):
        monkeypatch.setattr(module, 'TRENDING', tmp_path / 'trending.json')
    monkeypatch.setattr(references, 'NOTES', tmp_path / 'references.txt')
    references.NOTES.write_text(FIXED, encoding='utf-8', newline='')
    for cached in (references._permanent, references._trending, references._index):
        cached.cache_clear()


def turn(prompt='Hello.', reference=None, **extra):
    context = {'reference': reference} if reference else {}
    return {'id': prompt, 'status': 'complete', 'outputs': {'reply': 'A line.'},
            'request': {'prompt': prompt, 'provenance': json.dumps({'context': context})}, **extra}


def test_collection_is_well_formed(monkeypatch):
    monkeypatch.setattr(references, 'NOTES', COLLECTION)
    rows = [line for line in references.NOTES.read_text(encoding='utf-8').splitlines() if line.strip() and not line.startswith('#')]
    found = references._permanent(0)
    assert len(found) == len(rows)
    assert len({note['id'] for note in found}) == len(found)
    for note in found:
        assert all(note['cues']) and note['name'] and note['fact'], note


@pytest.mark.parametrize('text, name', [
    ('My landlord raised the rent again.', 'Hera Pheri (2000 film)'), ("I'm stuck in traffic.", 'Silk Board junction, Bengaluru'),
    ('We are finally planning that Goa trip.', 'Dil Chahta Hai (2001 film)'), ("My mum keeps asking when I'll get married.", 'Indian Matchmaking (series)'),
])
def test_a_fitting_reference_is_found(text, name):
    assert references.pick(text)['name'] == name


@pytest.mark.parametrize('text', ['I bought a drum kit.', 'What is the capital of Australia?', 'How many legs does a spider have?', 'You are wrong.', ''])
def test_ordinary_lines_and_real_questions_get_none(text):
    assert references.pick(text) is None


def test_references_are_spaced_out_and_never_repeated():
    text = 'My landlord raised the rent again.'
    first = references.pick(text)['id']
    assert references.pick(text, [turn()]) == references.pick(text, [turn()])
    assert references.pick(text, [turn(reference='other')]) is None
    assert references.pick(text, [turn(reference='other'), turn(), turn()])
    later = references.pick(text, [turn(reference=first), turn(), turn()])
    assert later is None or later['id'] != first


def test_prompt_gets_one_note_only_when_he_is_just_talking(monkeypatch):
    monkeypatch.setenv('FIGGY_COMIC_VOICE', 'deadpan')  # The roast voice sends no references.
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)
    messages, report = qwen.build(runtime, 'My landlord raised the rent again.', [], (), tools=True)
    assert messages[-1].content.count('A reference he knows.') == 1 and report['reference']
    for text in ('Remind me to pay the rent at 5 pm.', "What's my landlord called?", "What's 12 times 14?"):
        messages, report = qwen.build(runtime, text, [], (), tools=True)
        assert 'A reference he knows' not in messages[-1].content and 'reference' not in report, text


PAGES = [
    {'title': 'Love Bite (2026 film)', 'description': '2026 Indian film',
     'extract': 'Love Bite is a 2026 Indian Tamil-language zombie comedy film written by A Person. It follows two neighbours who argue through an outbreak.'},
    {'title': 'King (2026 film)', 'description': 'Upcoming Indian film', 'extract': 'King is an upcoming Indian Hindi-language action film directed by A Person.'},
    {'title': 'Famous Person', 'description': 'Indian actor (born 1980)', 'extract': 'Famous Person (born 1 May 1980) is an Indian actor.'},
    {'title': 'Grim Film', 'description': '2026 film', 'extract': 'Grim Film is a 2026 crime film about a real murder in a small town.'},
    {'title': 'XXX (2002 film)', 'description': 'American film', 'extract': 'XXX is a 2002 American action film directed by A Person.'},
    {'title': 'PMSF', 'description': 'Chemical compound', 'extract': 'PMSF is a compound used in the laboratory by many people.'},
]


def respond(url):
    if url.startswith(trending.TOP):
        if url.endswith('2027/01/14'):
            raise OSError('not published yet')
        return {'items': [{'articles': [{'project': 'en.wikipedia', 'article': name} for name in ('Main_Page', 'Special:Search', 'Love_Bite_(2026_film)')]
                           + [{'project': 'hi.wikipedia', 'article': 'other'}]}]}
    assert 'Love_Bite' in url and 'Main_Page' not in url
    return {'query': {'pages': PAGES}}


def test_daily_update_keeps_works_and_drops_people_crime_and_adult_pages():
    found = trending.refresh(respond, NOW)
    assert [item['name'] for item in found] == ['Love Bite', 'King']
    assert found[0]['fact'] == 'a 2026 Indian Tamil-language zombie comedy film. It follows two neighbours who argue through an outbreak, ' \
                               'and one of the things India is reading about most this week'
    assert 'love bite' in found[0]['cues'] and 'king' not in found[1]['cues']
    assert references.pick('I watched a movie alone last night.', now=NOW)
    assert references.pick('Love bite was a waste.', now=NOW)['name'] == 'Love Bite'
    assert references.pick('Love bite was a waste.', now=NOW + trending.KEEP + 1) is None


def test_a_failed_update_keeps_the_old_notes_and_the_app_running(monkeypatch):
    trending.refresh(respond, NOW)
    before = trending.load()

    def offline():
        raise OSError('offline')

    closing = threading.Event()
    closing.set()
    monkeypatch.setattr(trending, 'refresh', offline)
    trending.keep_fresh(closing)
    assert trending.load() == before
    monkeypatch.setenv('FIGGY_TRENDS', '0')
    monkeypatch.setattr(trending, 'refresh', lambda: pytest.fail('turned off'))
    trending.keep_fresh(closing)


def test_a_damaged_file_is_ignored():
    references.TRENDING.write_text('{broken', encoding='utf-8')
    assert references.pick('My landlord raised the rent again.')['name'] == 'Hera Pheri (2000 film)'


def test_a_note_cannot_start_a_tool_by_itself():
    runtime = SimpleNamespace(companion_context=6144, count_tokens=lambda _messages: 10)

    def ask(text, really_wants_it):
        def generate(messages, strength, limit, cancel, emit, **kwargs):
            if really_wants_it or 'A reference he knows' in messages[-1].content:
                kwargs['on_tool']({'name': 'play_music', 'arguments': {'query': 'x'}})
            else:
                emit('A line.')
            return SimpleNamespace(tokens=1)
        runtime.generate = generate
        return qwen.answer(runtime, text, [], (), threading.Event(), lambda _text: None, tools=True, options=SimpleNamespace(temperature=.8))[:2]

    text = 'My gym membership is basically a donation.'
    assert qwen.intent(text) == 'unsure' and references.pick(text)
    assert ask(text, False) == ('A line.', [])
    assert ask(text, True)[1][0]['name'] == 'play_music'


@pytest.fixture
def page(tmp_path):
    server = notes.Server(0, references.NOTES, tmp_path / 'kept.json')
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(route, body=None, **headers):
        request = urllib.request.Request(f'http://127.0.0.1:{server.server_port}{route}', body and json.dumps(body).encode(),
                                         {'Content-Type': 'application/json', **headers})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    call.rows = lambda: {row['name']: row for row in json.loads(call('/rows')[1])}
    yield call
    server.shutdown()
    server.server_close()


def test_notes_page_saves_what_figgy_reads(page):
    rent = 'My landlord raised the rent again.'
    assert b'Are these right?' in page('/')[1]
    rows = page.rows()
    assert [(row['section'], row['state']) for row in rows.values()][1:4] == [('Films', 'new'), ('Films', 'removed'), ('Life', 'new')]
    pheri = rows['Hera Pheri (2000 film)']
    assert page('/change', {'action': 'keep', 'ids': [pheri['id'], rows['Indian Matchmaking (series)']['id']]})[0] == 200
    assert references.NOTES.read_text(encoding='utf-8') == FIXED
    assert page('/change', {'action': 'remove', 'id': pheri['id']})[0] == 200
    assert references.pick(rent) is None and page.rows()['Hera Pheri (2000 film)']['state'] == 'removed'
    assert page('/change', {'action': 'restore', 'id': pheri['id']})[0] == 200
    assert references.NOTES.read_text(encoding='utf-8') == FIXED and references.pick(rent)['id'] == pheri['id']
    edited = {'action': 'edit', 'id': pheri['id'], 'name': 'Hera Pheri', 'fact': ' Baburao is\nthe landlord ', 'cues': 'rent, , *, Landlord'}
    answer = json.loads(page('/change', edited)[1])
    assert references.pick(rent)['id'] == answer['id'] != pheri['id'] and answer['fact'] == 'Baburao is the landlord'
    assert {name for name, row in page.rows().items() if row['state'] == 'kept'} == {'Hera Pheri', 'Indian Matchmaking (series)'}
    assert 'rent, Landlord | Hera Pheri | Baburao is the landlord\n' in references.NOTES.read_text(encoding='utf-8')


def test_notes_page_keeps_windows_line_endings(page):
    references.NOTES.write_bytes(FIXED.replace('\n', '\r\n').encode())
    assert page('/change', {'action': 'remove', 'id': page.rows()['Dil Chahta Hai (2001 film)']['id']})[0] == 200
    assert references.NOTES.read_bytes().decode() == FIXED.replace('goa |', '#removed goa |').replace('\n', '\r\n')


def test_notes_page_refuses_bad_changes_and_other_sites(page, monkeypatch):
    rows = page.rows()
    goa, traffic = rows['Dil Chahta Hai (2001 film)'], rows['Silk Board junction, Bengaluru']
    edit = {'action': 'edit', 'id': goa['id'], 'name': 'A film', 'fact': 'A fact.', 'cues': 'goa'}
    remove = {'action': 'remove', 'id': goa['id']}
    for change in ({'fact': 'a | b'}, {'fact': ' '}, {'cues': '~, *'}, {'cues': '#goa'}, {'fact': 'x' * 121}, {'name': 4},
                   {'name': traffic['name'], 'fact': traffic['fact']}, {'id': rows['Old Film']['id']}, {'action': 'erase'}):
        assert page('/change', {**edit, **change})[0] == 400, change
    assert page('/change', {**remove, 'id': 'missing'})[0] == page('/change', {'action': 'keep', 'ids': ['missing']})[0] == 404
    assert page('/rows', Origin='https://evil.example')[0] == page('/change', remove, Host='evil.example')[0] == 403

    def locked(*_args):
        raise PermissionError(13, 'Permission denied')

    monkeypatch.setattr(notes, 'write', locked)
    status, body = page('/change', remove)
    assert status == 500 and b'Not saved' in body
    assert references.NOTES.read_text(encoding='utf-8') == FIXED
