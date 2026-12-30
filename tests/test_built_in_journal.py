"""The journal built into Figgy: it has to answer like life.md, keep everything on this computer, and lose nothing."""
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from scripts.fake_journal import FakeJournal
from scripts.figgy_desktop import create_app
from services.agent import journal as tools
from services.agent.base import Ask, Refused
from services.agent.tools import Toolbox
from services.inference.work import JobError
from services.providers import journal as service
from services.storage.journal import PAGE, BuiltInJournal
from services.storage.store import Store
from tests.test_agent_journal import NoTodos, work


ORIGIN = 'http://127.0.0.1:8798'
TODAY = date(2026, 12, 29)
SETTINGS = ['FIGGY_JOURNAL_' + key for key in ('URL', 'TOKEN', 'SERVER', 'FOLDER')]


@pytest.fixture
def book(tmp_path):
    return BuiltInJournal(Store(tmp_path / 'figgy.sqlite3').connect, today=lambda: TODAY)


@pytest.fixture
def full(book):
    """The same days, tags and lists as in the stand-in for life.md."""
    model = FakeJournal()
    ids = {tag['id']: book.add_tag(tag['name'])['id'] for tag in model.tags}
    for entry in model.entries:
        book.add_entry(entry['date'], entry['content'], [{'tagId': ids[tag['tag_id']], 'value': tag['value']} for tag in entry['entry_tags']])
    for item in reversed([item for item in model.items if item['type'] != 'todo']):  # The newest comes first here.
        book.update_list_item(book.add_list_item(item['type'], item['content'])['id'], completed=item['is_completed'])
    return book


def toolbox(book):
    made = Toolbox(NoTodos(), now=lambda: datetime(2026, 12, 29, 11), folders={}, drives=[], journal=book.call, built_in=True)
    made.choose('journal')
    return made


def bare(value):
    """An answer without its ids and times, which differ between any two journals."""
    if isinstance(value, dict):
        return {key: bare(part) for key, part in value.items() if key not in ('id', 'tag_id', 'created_at')}
    return [bare(part) for part in value] if isinstance(value, list) else value


@pytest.mark.parametrize('name,values', [
    ('list_tags', {}),
    ('list_entries', {'startDate': '2026-12-01', 'endDate': '2026-12-29'}),
    ('list_entries', {'startDate': '2026-01-01', 'endDate': '2026-12-29', 'offset': 1, 'limit': 2}),
    ('list_entries', {'startDate': '2025-01-01', 'endDate': '2025-12-31'}),
    ('list_items', {'type': 'shopping'}), ('list_items', {'type': 'books_to_read', 'limit': 1}), ('list_items', {'type': 'books_read'}),
    ('add_list_item', {'type': 'shopping', 'content': 'Milk'}),
    ('add_entry', {'date': '2026-12-28', 'content': 'Slept badly.'}),
])
def test_it_answers_like_life_md(full, name, values):
    assert bare(full.call(name, **values)) == bare(FakeJournal()(name, **values))


def test_activity_by_day_is_the_same_too(full):
    span = {'startDate': '2026-11-01', 'endDate': '2026-12-29', 'includeDaily': True}
    mine, theirs = full.call('analyze_activity', **span), FakeJournal()('analyze_activity', **span)
    assert 'daily' not in full.call('analyze_activity', startDate='2026-11-01', endDate='2026-12-29')
    by_name = lambda tags: sorted(bare(tags), key=lambda tag: tag['name'])
    assert by_name(mine.pop('tags')) == by_name(theirs.pop('tags')) and mine == theirs


def test_a_job_makes_the_tag_he_names(book):
    box = toolbox(book)
    done = box.call('add_journal_entry', {'text': 'Went for a run.', 'tags': 'sport 4, Fun 5'}, 'Write in my journal for yesterday: went for a run. Tag it Sport 4.')
    assert done.receipt == 'Wrote in your journal for yesterday, Monday 28 December: "Went for a run." Tags: Sport 4.'
    assert [tag['name'] for tag in book.list_tags()['tags']] == ['Sport']  # "Fun" was the model's idea.
    box.call('add_journal_entry', {'text': 'Swam.', 'tags': 'SPORT'}, 'Journal: swam, tag SPORT')
    assert len(book.list_tags()['tags']) == 1
    assert 'Sport 4' in box.call('read_journal', {'period': 'yesterday'}, 'What did I write yesterday?').text


def test_no_tag_is_made_when_he_says_no(book):
    ask = toolbox(book).call('add_journal_entry', {'text': 'Felt wonderful and grateful after an inspiring morning.', 'tags': 'Mood'}, 'Write about my morning in my journal, tag Mood')
    assert isinstance(ask, Ask) and not book.list_tags()['tags'] and not book.overview()['entries']
    ask.run()
    assert book.overview()['entries'][0]['entry_tags'][0]['tags']['name'] == 'Mood'


def test_a_new_journal_says_that_it_is_empty(book):
    box = toolbox(book)
    assert box.call('list_journal_tags', {}).text == 'There are no journal tags yet.'
    assert 'no journal entry' in box.call('read_journal', {'period': 'today'}, 'What did I write today?').text
    assert 'is empty' in box.call('read_list', {'list': 'shopping'}).text


def test_lists_in_a_job(full):
    box = toolbox(full)
    assert '2 open, 1 done' in box.call('read_list', {'list': 'shopping'}).text
    assert box.call('change_list_item', {'item': 'eggs', 'done': 'yes'}, 'I bought the eggs').receipt == 'Ticked off "Eggs" on your shopping list.'
    assert box.call('change_list_item', {'item': 'Dune', 'done': 'yes'}, 'I finished Dune').receipt == 'Moved "Dune" to your list of books you have read.'
    assert 'Dune' in [item['content'] for item in full.overview()['lists']['books_read']]
    with pytest.raises(Refused, match='shopping, books to read, or books read'):
        box.call('add_to_list', {'list': 'journal tasks', 'item': 'Fix the bicycle'}, 'add fix the bicycle to my journal tasks')


def test_there_is_no_vault_to_offer(book):
    box = toolbox(book)
    assert 'save_thought' not in {item['function']['name'] for item in box.specs} and 'or tasks' not in str(box.specs)
    assert box.specs and tools.NAMES - {'save_thought'} <= {item['function']['name'] for item in box.specs}


@pytest.mark.parametrize('request_text,words', [
    ('What is in my Mindset Vault?', 'no vault here'), ('Delete my journal entry from yesterday', 'open my journal'), ('Fix the entry from Monday in my journal', 'open my journal'),
    ('Remove milk from my shopping list', 'open my journal')])
def test_what_only_the_panel_can_do_is_said_at_once(full, request_text, words):
    before = full.as_text()
    assert words in work(toolbox(full), request_text).run().text and full.as_text() == before


def test_life_md_keeps_its_own_rules():
    assert 'Mindset Vault' in tools.cannot('What is in my Mindset Vault?') and 'open my journal' not in tools.cannot('Delete my journal entry from yesterday')
    assert any(item['function']['name'] == 'save_thought' for item in tools.SPECS) and 'or tasks' in str(tools.SPECS)


def test_everything_is_still_there_after_a_restart(tmp_path):
    path = tmp_path / 'figgy.sqlite3'
    BuiltInJournal(Store(path).connect, today=lambda: TODAY).write('Café, 学习 and 🙂\nsecond line', tags='Study 3')
    entry, = BuiltInJournal(Store(path).connect, today=lambda: TODAY).overview()['entries']
    assert entry['content'] == 'Café, 学习 and 🙂\nsecond line' and entry['date'] == '2026-12-29' and entry['entry_tags'][0]['value'] == 3


def test_the_panel_writes_searches_and_deletes(book):
    book.write('Ran 5 km', '2026-12-27', 'Sport 4, #Outdoors, sport 3.5')
    book.write('Got 100% in the quiz', None, 'Study')
    book.write('Rested', tags=' , \n, ')
    ran = book.overview('ran')['entries'][0]
    assert {link['tags']['name']: link['value'] for link in ran['entry_tags']} == {'Sport': 3.5, 'Outdoors': None}  # The last word on a tag counts.
    assert [len(book.overview(words)['entries']) for words in ('', '100%', '%', '_', 'outdoors ran', 'nothing')] == [3, 1, 1, 0, 1, 0]
    book.delete('entry', ran['id'])
    assert len(book.overview()['entries']) == 2 and book.overview()['tags'] == ['Study']  # Tags that nobody uses go too.
    for kind, key in (('entry', ran['id']), ('tag', 'x')):
        with pytest.raises(JobError):
            book.delete(kind, key)


def test_a_tag_made_on_purpose_survives_another_deletion(book):
    book.add_tag('Music')
    book.delete('entry', book.write('A line', tags='Oops')['id'])
    assert book.overview()['tags'] == ['Music']


def test_older_entries_come_in_pages(book):
    for number in range(PAGE + 5):
        book.write(f'Entry {number}')
    first = book.overview()
    rest = book.overview(offset=first['nextOffset'])
    assert len(first['entries']) == PAGE and len(rest['entries']) == 5 and rest['nextOffset'] is None
    assert first['entries'][0]['content'] == f'Entry {PAGE + 4}'  # The newest of a day comes first.


def test_days_in_a_row(book):
    assert (book.overview()['streak'], book.overview()['monthDays']) == (0, 0)
    for day in ('2026-12-28', '2026-12-27', '2026-12-25', '2026-11-30'):
        book.write('x', day)
    assert (book.overview()['streak'], book.overview()['monthDays']) == (2, 3)  # Today can still be written.
    book.write('x')
    assert book.overview()['streak'] == 3


def test_wrong_input_changes_nothing(book):
    for bad in (lambda: book.write('   '), lambda: book.write(None), lambda: book.write('x', '29/12/2026'), lambda: book.write('x', tags='Sport 9'), lambda: book.write('x' * 10_001),
                lambda: book.add_list_item('todo', 'x'), lambda: book.add_list_item('shopping', ''), lambda: book.update_list_item('nope', completed=True),
                lambda: book.add_entry('2026-12-29', 'x', [{'tagId': 'gone', 'value': None}]), lambda: book.call('delete', kind='entry', id='x'), lambda: book.call('connect')):
        with pytest.raises(JobError) as error:
            bad()
        assert error.value.status == 400
    assert not book.overview()['entries']


def test_a_note_becomes_an_entry_of_today(book):
    assert book.save('progress', ' Finished. ')['date'] == '2026-12-29' and set(book.save('thought', 'Rest helps.')) == {'id', 'date'}
    assert [entry['content'] for entry in book.overview()['entries']] == ['Rest helps.', 'Finished.']
    with pytest.raises(ValueError):
        book.save('vault', 'x')


def test_the_copy_holds_everything(full):
    copy = full.as_text()
    assert copy.index('## 2026-11-26') < copy.index('## 2026-12-29') and 'Played football with Rohan.\nTags: Sport 4' in copy
    assert '## Shopping list' in copy and '- [x] Soap' in copy and '- [ ] Eggs' in copy and '## Books read' in copy


# The server.

@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in SETTINGS:
        monkeypatch.delenv(name, raising=False)
    return TestClient(create_app(tmp_path / 'data', ORIGIN, ''), base_url=ORIGIN)


def test_the_window_uses_the_built_in_journal(client, tmp_path):
    assert client.get('/api/bootstrap').json()['builtInJournal'] is True
    assert client.get('/api/tools/journal').json() == {'canWrite': True, 'builtIn': True}
    assert client.post('/api/tools/journal', json={'kind': 'progress', 'content': 'By voice.'}).json()['date'] == date.today().isoformat()
    assert client.post('/api/journal/write', json={'content': 'By hand.', 'tags': 'Sport 4'}).status_code == 200
    item = client.post('/api/journal/add', json={'type': 'shopping', 'content': 'Milk'}).json()
    assert client.post('/api/journal/change', json={'id': item['id'], 'completed': True}).json()['is_completed'] is True
    page = client.get('/api/journal').json()
    assert [entry['content'] for entry in page['entries']] == ['By hand.', 'By voice.'] and page['streak'] == 1
    assert client.get('/api/journal', params={'words': 'sport'}).json()['entries'][0]['content'] == 'By hand.'
    with patch('scripts.figgy_desktop.files.known_folders', return_value={'documents': tmp_path}):
        paths = [Path(client.post('/api/journal/export', json={}).json()['path']) for _ in range(2)]
    assert paths[0] != paths[1] and all('By hand.' in path.read_text(encoding='utf-8') for path in paths)
    assert client.post('/api/journal/delete', json={'kind': 'item', 'id': item['id']}).json() == {'deleted': True}
    assert [client.post('/api/journal/' + action, json=body).status_code for action, body in (('write', {}), ('delete', {}), ('nonsense', {}))] == [400, 400, 404]


@pytest.mark.parametrize('name', SETTINGS)
def test_a_journal_named_in_the_settings_wins(client, monkeypatch, tmp_path, name):
    """Even with only one of the settings, so that no entry of life.md's owner ends up here."""
    monkeypatch.setenv(name, 'something')
    app = create_app(tmp_path / 'other', ORIGIN, '')
    assert app.state.desktop.diary is None and app.state.desktop.toolbox().journal == service.call and not app.state.desktop.toolbox().built_in
    with TestClient(app, base_url=ORIGIN) as own:
        assert own.get('/api/bootstrap').json()['builtInJournal'] is False and own.get('/api/journal').status_code == 404
        with patch.object(service, 'save', return_value={'id': 'x', 'date': 'y'}) as save:
            own.post('/api/tools/journal', json={'kind': 'progress', 'content': 'Hello.'})
        save.assert_called_once_with('progress', 'Hello.')
