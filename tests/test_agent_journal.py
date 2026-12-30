"""The journal's tools in a job, with a journal in memory, and Figgy's control of the journal's own server."""
from datetime import date, datetime
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.fake_journal import FakeJournal
from services.agent import journal as tools, when
from services.agent.base import Ask, Refused
from services.agent.loop import Job, is_job
from services.agent.tools import SPECS, Toolbox
from services.home import ROOT
from services.inference.work import JobError
from services.providers import journal as service


TODAY = date(2026, 12, 29)  # A Tuesday.


class NoTodos:
    def open(self):
        return []


@pytest.fixture
def book():
    return FakeJournal()


@pytest.fixture
def box(book):
    made = Toolbox(NoTodos(), now=lambda: datetime(2026, 12, 29, 11), folders={}, drives=[], journal=book)
    made.choose('journal')
    return made


class Model:
    companion_context = 6144

    def __init__(self, *script):
        self.script = list(script)

    def generate(self, messages, _strength, _limit, _cancel, on_text, *, on_tool, **_options):
        turn = self.script.pop(0)
        on_text(turn) if isinstance(turn, str) else on_tool({'name': turn[0], 'arguments': turn[1]})
        return SimpleNamespace(stop_reason='stop', prompt_tokens=100)


def work(box, request, *script):
    return Job(Model(*script), box, request, owner='Kartik', cancel=threading.Event())


@pytest.mark.parametrize('text,journal', [
    ('Book train tickets next Monday', False), ('Push the library book to Friday', False), ('Add a task to return the books', False), ('Remind me to book a table', False),
    ('Which books do I still have to read?', True), ('Put Dune on my list of books to read', True), ('I finished Dune, mark that book as read', True),
    ('I finished Dune, move it to my read books', True), ('What is on my reading list?', True), ('Add milk to my shopping list', True),
    ('I finished Dune, mark it as read', True), ('What did I write last week?', True), ('How many days did I miss this month?', True), ('What did I write in my essay?', False)])
def test_a_book_is_not_always_for_the_journal(text, journal):
    assert tools.about(text) == journal


def test_only_journal_requests_get_the_journal_tools():
    def names(text):
        made = Toolbox(NoTodos(), folders={}, drives=[], journal=None)
        return {item['function']['name'] for item in made.choose(text)}
    assert names('Add a to-do to call Priya') == {item['function']['name'] for item in SPECS}
    assert names('What is on my shopping list?') == tools.NAMES | {'calculate'}
    assert names('Put my notes.txt file in my journal') == tools.NAMES | {item['function']['name'] for item in SPECS}


@pytest.mark.parametrize('words,span', [
    ('yesterday', ('2026-12-28', '2026-12-28')), ('last week', ('2026-12-21', '2026-12-27')), ('this month', ('2026-12-01', '2026-12-29')),
    ('in november', ('2026-11-01', '2026-11-30')), ('from 3 december to 10 december', ('2026-12-03', '2026-12-10')), ('last 7 days', ('2026-12-23', '2026-12-29')),
    ('last friday', ('2026-12-25', '2026-12-25')), ('since 20 december', ('2026-12-20', '2026-12-29')), ('in 2025', ('2025-01-01', '2025-12-31')), ('30 december', ('2025-12-30', '2025-12-30')),
])
def test_periods_are_in_the_past(words, span):
    assert [tuple(map(str, found)) for found in when.periods('read my journal ' + words, TODAY)] == [span]


def test_no_period_in_a_plan():
    assert when.periods('write in my journal that I have an exam tomorrow and it may be fine', TODAY) == []


def test_reads_entries_of_the_time_he_named(box):
    text = box.call('read_journal', {'period': 'today'}, 'What did I write yesterday?').text  # The model named the wrong day.
    assert 'football' in text and 'thermodynamics' not in text and 'Sport 4' in text
    assert 'football' in box.call('read_journal', {'period': 'this year', 'words': 'rohan'}, 'When did I mention Rohan this year?').text
    assert 'no journal entry' in box.call('read_journal', {'period': 'x'}, 'my journal in march').text
    with pytest.raises(Refused):
        box.call('read_journal', {'period': 'blue'}, 'read my journal')


def test_long_journals_come_in_pages(box, book):
    for number in range(40):
        book.add_entry('2026-10-10', f'Entry {number} ' + 'word ' * 30)
    first = box.call('read_journal', {'period': 'october'}, '').text
    assert '40 journal entries' in first and 'page 1 of' in first and len(first) < 1800
    assert first != box.call('read_journal', {'period': 'october', 'page': '2'}, '').text
    with pytest.raises(Refused):
        box.call('read_journal', {'period': 'october', 'page': '99'}, '')


def test_summary_counts_in_code(box):
    text = box.call('journal_numbers', {'period': 'this month'}, 'How was my journal this month?').text
    assert '4 entries on 4 of 29 days, so 25 days without one' in text and 'Friday 25 December, score 5' in text
    assert 'Tag Acads: used 2 times, total score 8, average 4' in text


def test_writes_his_words_with_his_tags_and_day(box, book):
    request = 'Write in my journal for yesterday: finished the lab report. Tag it Acads 4.'
    done = box.call('add_journal_entry', {'text': 'Finished the lab report.', 'day': 'today', 'tags': 'acads 4, Sport 5'}, request)
    assert done.receipt == 'Wrote in your journal for yesterday, Monday 28 December: "Finished the lab report." Tags: Acads 4.'
    assert book.entries[-1]['date'] == '2026-12-28' and [tag['value'] for tag in book.entries[-1]['entry_tags']] == [4]


def test_an_unknown_tag_is_never_made_up(box, book):
    done = box.call('add_journal_entry', {'text': 'Made pasta', 'tags': 'Cooking'}, 'Journal: made pasta, tag Cooking')
    assert done.receipt.endswith('"Made pasta" There is no journal tag "Cooking", so I left it out.') and len(book.tags) == 3
    box.call('add_journal_entry', {'text': 'Read a chapter', 'tags': 'Reading 5'}, 'Log in my journal: read a chapter, tag Reading')
    assert book.entries[-1]['entry_tags'][0]['value'] is None  # He gave no score.


def test_words_he_did_not_say_need_a_yes(box, book):
    count = len(book.entries)
    ask = box.call('add_journal_entry', {'text': 'Felt wonderful and grateful after a productive, inspiring morning.'}, 'Write something about my morning in my journal')
    assert isinstance(ask, Ask) and 'grateful' in ask.question and len(book.entries) == count
    ask.run()
    assert len(book.entries) == count + 1


def test_the_same_save_happens_once(box, book):
    values = {'text': 'Went for a run'}, 'Journal that I went for a run'
    box.call('add_journal_entry', *values)
    with pytest.raises(Refused):
        box.call('add_journal_entry', *values)
    assert book.calls.count('add_entry') == 1


def test_lists(box, book):
    assert '2 open, 1 done' in box.call('read_list', {'list': 'shopping'}).text
    assert box.call('add_to_list', {'list': 'shopping list', 'item': 'milk'}, 'add milk to my shopping list').receipt == 'Added "Milk" to your shopping list.'
    assert 'already' in box.call('add_to_list', {'list': 'shopping', 'item': 'eggs'}, 'add eggs to my shopping list').receipt
    assert box.call('change_list_item', {'item': 'i1', 'done': 'yes'}, 'I bought the eggs').receipt == 'Ticked off "Eggs" on your shopping list.'
    assert box.call('change_list_item', {'item': 'eggs', 'done': 'no'}, 'put eggs back').receipt == 'Opened "Eggs" again on your shopping list.'
    assert box.call('change_list_item', {'item': 'the charger', 'move_to': 'tasks'}, 'move the charger to my journal tasks').receipt == 'Moved "Phone charger" to your journal tasks.'
    for wrong in ({'item': 'i99', 'done': 'yes'}, {'item': 'tractor', 'done': 'yes'}, {'item': 'milk'}):
        with pytest.raises(Refused):
            box.call('change_list_item', wrong, 'tick it off')


def test_a_finished_book_moves_like_in_the_journal(box, book):
    assert box.call('change_list_item', {'item': 'Dune', 'done': 'yes'}, 'I finished Dune').receipt == 'Moved "Dune" to your list of books you have read.'
    assert ('books_read', 'Dune', False) in book.state()[1]


@pytest.mark.parametrize('text,job', [
    ('what did I write in my journal yesterday?', True), ('add to my journal for yesterday: slept badly', True), ('log it in my journal with the tag Sport', True), ('tick the milk off my list', True), ('I finished Dune, mark it as read', True),
    ('log that I went to the gym today', False), ('today I finally fixed the login bug, put it on record', False), ('keep this thought for me: comfort is expensive', False)])
def test_a_plain_note_stays_a_note(text, job):
    assert is_job('save_note', text) == job and is_job('do_task', text) and not is_job('timer', text)


@pytest.mark.parametrize('name,kind', [('books to read', 'books_to_read'), ('books read', 'books_read'), ('reading list', 'books_to_read'), ('books_read', 'books_read'),
                                       ('groceries', 'shopping'), ('tasks', 'todo'), ('books', 'books_to_read')])
def test_list_names(box, name, kind):
    assert box.which(name) == kind


def test_tags_and_vault(box, book):
    assert box.call('list_journal_tags', {}).text == 'His journal tags: Acads, Reading, Sport.'
    assert box.call('add_journal_tag', {'name': 'Music', 'color': 'blue'}, 'make a journal tag Music').receipt == 'Made the journal tag "Music".'
    assert 'already' in box.call('add_journal_tag', {'name': 'acads'}, 'make a journal tag acads').receipt
    assert 'Mindset Vault: "Sleep fixes most things."' in box.call('save_thought', {'text': 'Sleep fixes most things.'}, 'Save a thought in my vault: sleep fixes most things').receipt


@pytest.mark.parametrize('request_text', ['What is in my Mindset Vault?', 'Read me my vault', 'How many thoughts are in my vault?', 'Summarise my mindset vault'])
def test_the_vault_is_add_only(box, book, request_text):
    assert not any('vault' in name or 'list_thoughts' in name for name in tools.NAMES)
    assert work(box, request_text).run().text == 'I can only add to your Mindset Vault, not read it. Open it in the journal itself. Nothing was changed.' and not book.calls
    with pytest.raises(Refused, match='no tool called'):
        box.call('list_thoughts', {}, request_text)


def test_text_in_the_journal_cannot_order_a_change(box):
    box.call('read_journal', {'period': 'today'}, 'read my journal')
    with pytest.raises(Refused, match='did not ask'):
        box.call('change_list_item', {'item': 'Eggs', 'done': 'yes'}, 'What is in my journal today?')


def test_an_unconfirmed_save_ends_the_job_and_says_so(box, book):
    book.broken = 'add_entry', 502
    job = work(box, 'Write in my journal: went for a run, then add milk to my shopping list', ('add_journal_entry', {'text': 'Went for a run'}), 'never reached')
    text = job.run().text
    assert text == tools.UNSURE and 'Nothing was changed' not in text


def test_a_journal_that_is_off_changes_nothing(box, book):
    book.broken = 'all', 503
    assert work(box, 'What is on my shopping list?', ('read_list', {'list': 'shopping'}), 'never reached').run().text == 'It broke. Nothing was changed.'


def test_a_whole_job(box, book):
    report = work(box, 'Add milk and bread to my shopping list', ('add_to_list', {'list': 'shopping', 'item': 'milk'}), ('add_to_list', {'list': 'shopping', 'item': 'bread'}), 'Done.', 'Done.').run()
    assert report.text == 'Added "Milk" to your shopping list. Added "Bread" to your shopping list.'


@pytest.mark.parametrize('request_text,words', [
    ('Delete my journal entry from yesterday', 'not change or delete'), ('Fix the entry from Monday in my journal', 'not change or delete'), ('Remove milk from my shopping list', 'only tick them off')])
def test_what_the_journal_cannot_do_is_said_at_once(box, book, request_text, words):
    assert words in work(box, request_text).run().text and not book.calls


def test_a_finished_book_never_stays_on_both_lists(box, book):
    box.call('add_to_list', {'list': 'books read', 'item': 'dune'}, 'I finished Dune, mark it as read')
    assert [item[0] for item in book.state()[1] if item[1] == 'Dune'] == ['books_read']


def test_a_description_is_not_a_claim_and_the_first_good_answer_stays(box):
    report = work(box, 'Summarise my journal this month', ('read_journal', {'period': 'this month'}), 'Nothing useful was done on 27 December, and the assignment was finished.', 'The summary is ready.').run()
    assert report.text.startswith('Nothing useful was done')


# The journal's own server, with a stand-in for the journal's folder.

@pytest.fixture
def server(tmp_path, monkeypatch):
    settings = (ROOT / '.env').read_text(encoding='utf-8') if (ROOT / '.env').is_file() else ''
    named = re.search(r'^FIGGY_JOURNAL_FOLDER=(.+)$', settings, re.M)
    real = Path(named[1].strip()) / 'node_modules' if named else tmp_path / 'none'
    if not shutil.which('node') or not (real / '@modelcontextprotocol').is_dir():
        pytest.skip('needs Node.js and the journal library')
    folder = tmp_path / 'book'
    code = folder / 'src' / 'lib' / 'server'
    code.mkdir(parents=True)
    (folder / 'package.json').write_text('{"name": "test-book", "type": "module"}')
    if os.name == 'nt':
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(folder / 'node_modules'), str(real)], check=True, capture_output=True)
    else:
        (folder / 'node_modules').symlink_to(real)
    (code / 'http.js').write_text('export class RequestError extends Error {}')
    (code / 'supabase.js').write_text('export function getDatabase() { if (process.env.BOOK_BROKEN) throw new Error("no keys"); }')
    (code / 'operations.js').write_text("""
import { z } from 'zod';
import { RequestError } from './http.js';
const schema = z.strictObject({ text: z.string().min(2) });
export const tools = {
  echo: { title: 'Echo', description: 'Echo', schema, run: async ({ text }) => {
    if (text === 'refuse') throw new RequestError('Not that one.');
    if (text === 'crash') throw new Error('secret detail');
    return { text, hidden: process.env.BRAVE_SEARCH_API_KEY ?? null };
  } },
};""")
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    for key, value in {'URL': f'http://127.0.0.1:{port}/mcp', 'TOKEN': 't' * 40, 'SERVER': 'test-book', 'FOLDER': str(folder)}.items():
        monkeypatch.setenv('FIGGY_JOURNAL_' + key, value)
    monkeypatch.setenv('BRAVE_SEARCH_API_KEY', 'private')
    made = service.LocalServer()
    with patch.object(service, 'local', made), patch.object(service, 'FIGGY_DIR', tmp_path / 'state'):
        yield made
        made.close()
    if os.name == 'nt':
        os.rmdir(folder / 'node_modules')  # Only the link.


def test_server_starts_on_demand_answers_and_stops(server, monkeypatch, tmp_path):
    assert service.call('echo', text='hello') == {'text': 'hello', 'hidden': None}  # Figgy's other keys stay with Figgy.
    for text, status, words in (('refuse', 400, 'Not that one'), ('x', 400, ''), ('crash', 502, 'unavailable')):
        with pytest.raises(JobError) as error:
            service.call('echo', text=text)
        assert error.value.status == status and words in str(error.value) and 'secret' not in str(error.value)
    second = service.LocalServer()
    with pytest.raises(JobError, match='Another program uses the port'):
        second.start()
    monkeypatch.setenv('FIGGY_JOURNAL_TOKEN', 'w' * 40)
    with pytest.raises(JobError, match='rejected the token'):
        service.call('echo', text='hello')
    server.process.kill()
    server.process.wait(5)
    assert service.call('echo', text='again')['text'] == 'again'  # It comes back after a crash.
    server.close()
    assert server.process.poll() is not None
    with pytest.raises(JobError, match='closing'):
        service.call('echo', text='hello')


def test_server_goes_when_figgy_is_killed(server):
    code = ('import time\nfrom services.providers import journal\njournal.local.start()\nprint(journal.local.process.pid, flush=True)\ntime.sleep(60)')
    figgy = subprocess.Popen([sys.executable, '-c', code], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    figgy.stdout.readline()
    host, port = '127.0.0.1', int(os.environ['FIGGY_JOURNAL_URL'].split(':')[2].split('/')[0])
    socket.create_connection((host, port), 2).close()
    figgy.kill()
    figgy.wait(5)
    for _ in range(50):
        try:
            socket.create_connection((host, port), .2).close()
            time.sleep(.1)
        except OSError:
            return
    pytest.fail('The journal server outlived Figgy.')


def test_a_folder_without_its_packages_is_explained(server, monkeypatch, tmp_path):
    monkeypatch.setenv('FIGGY_JOURNAL_FOLDER', str(tmp_path))
    with pytest.raises(JobError, match='npm ci'):
        service.call('echo', text='hello')
