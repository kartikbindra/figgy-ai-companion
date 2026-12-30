"""Jobs with a scripted model: what the tools allow, what needs a yes, and what the report may claim."""
from contextlib import contextmanager
from datetime import date, datetime
import sqlite3
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.agent import files, when
from services.agent.loop import Job, claimed, is_job, not_yet, tokens, unproven
from services.agent.todos import Todos
from services.agent.tools import SPECS, Ask, Done, Refused, Toolbox
from services.comic import qwen
from services.inference.work import GenerationOptions, GenerationResult
from services.providers.ollama import OllamaRuntime
from scripts.figgy_desktop import Desktop


TODAY = date(2026, 12, 29)  # A Tuesday.
ANY = 'add, change, finish, delete, save, move, folder'  # Words that allow every tool.


@pytest.fixture(autouse=True)
def at_home(tmp_path, monkeypatch):
    if not files.WINDOWS:
        monkeypatch.setenv('HOME', str(tmp_path))  # Elsewhere a job may change files only in the home folder.


@pytest.fixture
def box(tmp_path):
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row

    @contextmanager
    def connect():
        with db:
            yield db

    folders = {name: tmp_path / name for name in ('desktop', 'documents', 'downloads')}
    for folder in folders.values():
        folder.mkdir()
    (folders['documents'] / 'notes.txt').write_text('Call Priya about the hall on 4 January.', encoding='utf-8')
    (folders['downloads'] / 'beach.jpg').write_bytes(b'\xff\xd8\0\0')
    yield Toolbox(Todos(connect), now=lambda: datetime(2026, 12, 29, 11), folders=folders, drives=[])
    db.close()


class Model:
    """Plays back tool calls (name, arguments) and final answers (text)."""
    companion_context = 6144

    def __init__(self, *script):
        self.script, self.seen = list(script), []

    def generate(self, messages, _strength, _limit, _cancel, on_text, *, on_tool, **_options):
        self.seen.append(list(messages))
        turn = self.script.pop(0)
        if isinstance(turn, str):
            on_text(turn)
        else:
            on_tool({'name': turn[0], 'arguments': turn[1]})
        return SimpleNamespace(stop_reason='stop', prompt_tokens=100)


def job(box, request, *script, cancel=None):
    return Job(Model(*script), box, request, owner='Sam', cancel=cancel or threading.Event())


def test_dates_in_his_words():
    expected = {'tomorrow': '2026-12-30', 'Friday': '2027-01-01', 'next Monday': '2027-01-04', 'tuesday': '2027-01-05', '4 January': '2027-01-04',
                'Jan 4th': '2027-01-04', 'by 30 December': '2026-12-30', 'in 2 weeks': '2027-01-12', '2027-02-03': '2027-02-03'}
    for text, day in expected.items():
        assert str(when.parse(text, TODAY)) == day, text
    for text in ('soon', '2026-02-30', '31 June', 'month', ''):
        assert when.parse(text, TODAY) is None, text


def test_the_day_comes_from_him_and_not_from_the_model(box):
    assert when.spoken('move it from 4 January to next Friday, I may go today', TODAY) == {date(2027, 1, 4), date(2027, 1, 1), TODAY}
    box.call('add_todo', {'text': 'buy milk', 'due': '2027-01-01'}, 'add buy milk, due tomorrow')
    assert box.todos.open()[0]['due'] == date(2026, 12, 30)
    with pytest.raises(Refused, match='He named these days'):
        box.call('add_todo', {'text': 'x', 'due': '2027-02-02'}, 'add x for Monday or Friday')


def test_moving_the_day_keeps_the_words(box):
    box.todos.add('Return library book', date(2026, 12, 28))
    box.call('change_todo', {'id': 'library', 'text': 'Push the library book', 'due': 'friday'}, 'Push the library book to Friday')
    assert box.todos.open()[0]['text'] == 'Return library book' and box.todos.open()[0]['due'] == date(2027, 1, 1)


def test_a_todo_gets_a_receipt_and_no_invented_date(box):
    done = box.call('add_todo', {'text': 'buy milk', 'due': 'tomorrow'}, 'add buy milk tomorrow')
    assert done.receipt == 'Added "Buy milk" to your to-do list, due tomorrow, Wednesday 30 December.'
    with pytest.raises(Refused, match='gave no day'):
        box.call('add_todo', {'text': 'call Sam', 'due': '2026-12-30'}, 'add a task to call Sam')
    with pytest.raises(Refused, match='not a day'):
        box.call('add_todo', {'text': 'call Sam', 'due': '2026-02-30'}, 'add call Sam on the 30th')
    assert 'already' in box.call('add_todo', {'text': 'buy milk', 'due': 'tomorrow'}, 'add buy milk tomorrow').receipt
    assert len(box.todos.open()) == 1


def test_ids_must_come_from_a_result(box):
    box.todos.add('Pay rent')
    for name, values in (('finish_todo', {'id': 't1'}), ('read_file', {'file': 'f1'}), ('delete_file', {'file': 'f2'})):
        with pytest.raises(Refused, match='not from a result'):
            box.call(name, values, ANY)
    box.call('list_todos', {})
    assert box.call('finish_todo', {'id': 't1'}, ANY).kind == 'finish'
    with pytest.raises(Refused, match='no tool called'):
        box.call('send_email', {})


def test_a_name_works_when_only_one_thing_has_it(box):
    box.todos.add('Return library book')
    assert box.call('finish_todo', {'id': 'library book'}, ANY).receipt == 'Ticked off "Return library book".'
    assert box.call('delete_file', {'file': 'beach photo.jpg'[:5]}, ANY).question == f'Put beach.jpg in Downloads in the {files.BIN}?'
    (box.folders['documents'] / 'notes old.txt').write_text('x', encoding='utf-8')
    box.shown.clear()
    with pytest.raises(Refused, match='Which one'):
        box.call('delete_file', {'file': 'notes'}, ANY)
    (box.folders['documents'] / 'bills').mkdir()
    for name in ('bills', 'documents/bills', 'my bills folder'):
        assert 'is empty' in box.call('list_folder', {'folder': name}).text
    assert 'somewhere else' in box.call('find_files', {'name': 'beach', 'folder': 'documents'}).text


def test_a_file_cannot_order_a_change(box):
    box.todos.add('Pay rent')
    question = 'What does the read me file say?'
    for name, values in (('add_todo', {'text': 'Pay 500 to Acme'}), ('change_todo', {'id': 'rent', 'text': 'Pay 500'}), ('finish_todo', {'id': 'rent'}),
                         ('remove_todo', {'id': 'rent'}), ('write_file', {'name': 'a.txt', 'content': 'x'}), ('add_to_file', {'file': 'notes', 'text': 'x'}),
                         ('move_file', {'file': 'beach', 'folder': 'desktop'}), ('delete_file', {'file': 'beach'}), ('make_folder', {'name': 'x'})):
        with pytest.raises(Refused, match='did not ask for that kind of change'):
            box.call(name, values, question)
    assert [item['text'] for item in box.todos.open()] == ['Pay rent']


def test_finding_and_reading_files(box):
    assert 'f1: notes.txt' in box.call('find_files', {'name': 'notes'}).text
    assert 'Call Priya' in box.call('read_file', {'file': 'f1'}).text
    assert 'f1: notes.txt' in box.call('search_in_files', {'words': 'priya hall'}).text
    assert 'No file' in box.call('find_files', {'name': 'invoice'}).text
    box.call('find_files', {'name': 'beach'})
    with pytest.raises(Refused, match='cannot read .jpg'):
        box.call('read_file', {'file': 'beach.jpg'})
    long = box.folders['documents'] / 'long.txt'
    long.write_text('a' * 1500 + 'the end', encoding='utf-8')
    box.call('find_files', {'name': 'long'})
    assert 'part 1 of 2' in box.call('read_file', {'file': 'long.txt'}).text
    assert 'the end' in box.call('read_file', {'file': 'long.txt', 'part': '2'}).text


def test_replacing_moving_and_deleting_wait_for_a_yes(box):
    notes = box.folders['documents'] / 'notes.txt'
    box.call('find_files', {'name': 'notes'})
    before = notes.read_text(encoding='utf-8')
    asked = [box.call('write_file', {'name': 'notes.txt', 'content': 'new'}, ANY), box.call('delete_file', {'file': 'f1'}, ANY),
             box.call('move_file', {'file': 'f1', 'folder': 'desktop'}, ANY), box.call('write_file', {'name': 'run.py', 'content': 'print()'}, ANY)]
    assert all(isinstance(step, Ask) for step in asked)
    assert asked[0].question == 'Replace everything in notes.txt in Documents?'
    assert notes.read_text(encoding='utf-8') == before and not (notes.parent / 'run.py').exists()
    assert asked[2].run().receipt == 'Moved notes.txt in Documents to Desktop.'
    assert (box.folders['desktop'] / 'notes.txt').exists()


def test_a_yes_does_not_count_for_a_file_that_changed_since(box):
    notes = box.folders['documents'] / 'notes.txt'
    ask = box.call('write_file', {'name': 'notes.txt', 'content': 'new'}, ANY)
    notes.write_text('He edited this in the meantime.', encoding='utf-8')
    with pytest.raises(Refused, match='changed after the question'):
        ask.run()
    assert notes.read_text(encoding='utf-8').startswith('He edited')


def test_system_and_private_files_are_out_of_reach(box, tmp_path, monkeypatch):
    monkeypatch.setenv(*('SystemRoot', str(tmp_path / 'downloads')) if files.WINDOWS else ('HOME', str(tmp_path / 'documents')))
    box.call('find_files', {'name': 'beach'})
    with pytest.raises(Refused, match=f'belongs to {files.SYSTEM}'):
        box.call('delete_file', {'file': 'f1'}, ANY)
    monkeypatch.setattr(files, 'ROOT', tmp_path / 'documents')
    (tmp_path / 'documents' / '.env').write_text('KEY=secret', encoding='utf-8')
    assert files.private(tmp_path / 'documents' / '.env') and '.env' not in box.call('list_folder', {'folder': 'documents'}).text
    with pytest.raises(ValueError, match='private'):
        files.read(tmp_path / 'documents' / '.env')
    for name in ('..\\x.txt', 'a/b.txt', 'nul.txt', 'x.txt '[:-1] + ':s'):
        with pytest.raises(Refused, match='file name cannot'):
            box.call('write_file', {'name': name, 'content': 'x'}, ANY)


def test_a_search_stops_at_his_own_folders_when_the_name_is_there(tmp_path):
    for name in ('mine', 'drive'):
        (tmp_path / name).mkdir()
    (tmp_path / 'drive' / 'tax letter.txt').write_text('x', encoding='utf-8')
    (tmp_path / 'mine' / 'tax.txt').write_text('x', encoding='utf-8')
    places = [[tmp_path / 'mine'], [tmp_path / 'drive']]
    assert [path.name for path in files.find_nearest('tax', places)[0]] == ['tax.txt']
    assert [path.name for path in files.find_nearest('tax letter', places)[0]] == ['tax letter.txt']
    assert [path.name for path in files.find_nearest('tax return', places)[0]] == ['tax.txt']


def test_a_search_inside_files_ignores_word_endings(box):
    assert 'f1: notes.txt' in box.call('search_in_files', {'words': 'calling Priya about the halls'}).text


def test_a_month_finds_its_short_name(tmp_path):
    for name in ('invoice_oct.txt', 'doctor.txt', 'marching band.txt'):
        (tmp_path / name).write_text('x', encoding='utf-8')
    assert [path.name for path in files.find('October', [tmp_path])[0]] == ['invoice_oct.txt']
    assert not files.find('November', [tmp_path])[0]


def test_a_search_inside_the_wrong_folder_looks_elsewhere(box):
    found = box.call('search_in_files', {'words': 'Priya hall', 'folder': 'downloads'}).text
    assert found.startswith('Not in') and 'notes.txt' in found


def test_a_move_does_only_what_he_asked(box):
    box.call('find_files', {'name': 'beach'})
    both = {'file': 'f1', 'folder': 'desktop', 'name': 'sea.jpg'}
    assert box.call('move_file', both, 'Move the beach photo to my desktop').question == 'Move beach.jpg in Downloads to Desktop?'
    assert box.call('move_file', both, 'Make a folder called Trips and move the sea photo').question == 'Move beach.jpg in Downloads to Desktop?'
    assert box.call('move_file', both, 'Rename the beach photo to sea').question == 'Rename beach.jpg in Downloads to sea.jpg?'
    assert box.call('move_file', both, 'Move the beach photo to my desktop and call it sea').question == 'Move beach.jpg in Downloads to Desktop as sea.jpg?'


def test_a_folder_named_as_the_new_name_is_the_place_to_move_to(box):
    (box.folders['documents'] / 'Trips').mkdir()
    box.call('find_files', {'name': 'beach'})
    asked = box.call('move_file', {'file': 'f1', 'folder': 'documents', 'name': 'Trips'}, 'Make a folder called Trips in Documents and move the beach photo into it')
    assert asked.question == 'Move beach.jpg in Downloads to Trips in Documents?'
    assert asked.run().receipt == 'Moved beach.jpg in Downloads to Trips in Documents.' and (box.folders['documents'] / 'Trips' / 'beach.jpg').exists()


def test_a_day_that_is_not_in_the_file_is_left_out(box):
    box.call('find_files', {'name': 'notes'})
    box.call('read_file', {'file': 'f1'})
    assert box.call('add_todo', {'text': 'Call Rohan', 'due': '2027-01-07'}, 'add what my notes say').receipt == 'Added "Call Rohan" to your to-do list.'
    assert box.call('add_todo', {'text': 'Call Priya', 'due': '2027-01-04'}, 'add what my notes say').receipt.endswith('4 January 2027.')


def test_a_crash_while_replacing_keeps_the_old_file(tmp_path):
    path = tmp_path / 'a.txt'
    path.write_text('old', encoding='utf-8')
    with patch('services.agent.files.os.replace', side_effect=OSError), pytest.raises(OSError):
        files.write(path, 'new')
    assert path.read_text(encoding='utf-8') == 'old' and len(list(tmp_path.iterdir())) == 1


def test_a_job_uses_results_and_reports_from_receipts(box):
    work = job(box, 'Add a to-do from my notes and call her', ('find_files', {'name': 'notes'}), ('read_file', {'file': 'f1'}),
               ('add_todo', {'text': 'Call Priya', 'due': '4 January'}), 'I called Priya for you!', *['I called her and sent an email.'] * 3)
    report = work.run()
    assert report.text == 'Added "Call Priya" to your to-do list, due Monday 4 January 2027. I did not do the rest.'
    results = [message for message in work.runtime.seen[2] if message.role == 'tool']
    assert [message.tool_name for message in results] == ['find_files', 'read_file'] and 'hall' in results[1].content


def test_one_simple_change_ends_with_its_receipt(box):
    box.todos.add('Pay rent')
    work = job(box, 'I paid the rent, tick it off', ('finish_todo', {'id': 't1'}))
    assert work.run().text == 'Ticked off "Pay rent".' and 't1: Pay rent' in work.runtime.seen[0][1].content
    work = job(box, 'Tick off the milk and the bread', 'I found neither.')
    assert 'to-do list now' not in work.head[1].content


def test_he_does_not_talk_about_his_tools(box):
    box.todos.add('Pay rent')
    done = job(box, 'Push the rent to Friday and email Dev', ('change_todo', {'id': 't1', 'due': 'Friday'}),
               *['I did not call a tool to push it. It is not moved unless a specific tool is used for that. I could not reach Dev.'] * 3).run().text
    assert 'tool' not in done and 'I could not reach Dev.' in done and done.startswith('Changed the to-do')


def test_a_false_claim_is_never_reported(box):
    report = job(box, 'Water my plants', *['I have watered them and sent you an email.'] * 3).run()
    assert report.text == 'I did not do that. Nothing was changed.'


def test_what_no_tool_can_do_is_said_at_once(box):
    assert job(box, 'Can you email my notes to Priya?').run().text == 'I cannot send anything yet. Nothing was changed.'
    assert job(box, 'Print the notes').run().text.startswith('I cannot print yet.')
    report = job(box, 'Add milk to my list and email it to Priya', ('add_todo', {'text': 'milk'}), 'Done.', 'Done.').run()
    assert report.text == 'Added "Milk" to your to-do list. I cannot send anything yet.'
    for text in ('Find the email setup file', 'Read my text file', 'Move the print and scan folder to Documents', 'Which book is in my notes?'):
        assert not_yet(text) == ('', ''), text


def test_announcing_a_step_is_not_an_answer(box):
    work = job(box, 'Fix my resume', 'Let me find your resume first.', 'I cannot do that.')
    assert work.run().text == 'I cannot do that.'


def test_an_invented_number_falls_back_to_the_result(box):
    report = job(box, 'When is the hall call?', ('search_in_files', {'words': 'hall'}), *['On 9 January.'] * 4).run()
    assert report.text.startswith('This is what I found.') and '4 January' in report.text


def test_a_question_stops_the_job_until_he_answers(box):
    script = (('find_files', {'name': 'beach'}), ('delete_file', {'file': 'f1'}))
    photo = box.folders['downloads'] / 'beach.jpg'
    work = job(box, 'Delete the beach photo', *script)
    assert work.run().question == f'Put beach.jpg in Downloads in the {files.BIN}?' and photo.exists()
    assert work.answer(False).text == 'Okay, I left that alone.' and photo.exists()
    work = job(box, 'Delete the beach photo', *script)
    work.run()
    with patch('services.agent.files.recycle', lambda path: path.unlink()):
        assert work.answer(True).text == f'Put beach.jpg in Downloads in the {files.BIN}.'


def test_the_same_failing_call_twice_ends_the_job(box):
    report = job(box, 'Read f9', ('read_file', {'file': 'f9'}), ('read_file', {'file': 'f9'})).run()
    assert report.text == 'I got stuck before finishing the job. Nothing was changed.'


def test_long_results_are_shortened_to_fit(box):
    work = job(box, 'x', 'done')
    for number in range(12):
        work.result('read_file', f'{number} ' + '9' * 1400)
    assert work.fit() <= 6144 and work.messages[-1].content.endswith('9' * 1400) and 'cut to save room' in work.messages[2].content


def test_a_stopped_job_says_what_was_already_done(box):
    cancel = threading.Event()
    work = job(box, 'Add milk and eggs', ('add_todo', {'text': 'milk'}), 'x', cancel=cancel)
    work.on_step = lambda _step: cancel.set()
    with pytest.raises(InterruptedError):
        work.run()
    assert work.interrupted() == 'Already done before it stopped: Added "Milk" to your to-do list.'


def test_proof_and_claims():
    known = 'Dentist 2027-01-02, 15:30. Amount due: 1249.50'
    assert unproven('At 3:30 pm on January 2, for 1,249.50.', known) == []
    assert unproven('At 4 pm, write to a@b.test', known) == ['4', 'a@b.test']
    sent = [SimpleNamespace(kind='add')]
    assert claimed('I have deleted the file.', sent) and not claimed('I have added it.', sent)
    assert not claimed('I could not delete the file.', []) and not claimed('The file says the hall is booked.', [])
    assert tokens('1234567890') >= 10


def test_every_tool_exists():
    for item in SPECS:
        assert callable(getattr(Toolbox, item['function']['name']))
    assert Done('x').receipt == ''


# The desktop: one chat turn holds the whole job.

def talk(app, text, *script, tools=True):
    """Send a message with a scripted model. An insult is always the last line of the script."""
    script = list(script)

    def generate(_runtime, _messages, _strength, _limit, _cancel, emit, *, on_tool=None, **_options):
        turn = script.pop(0)
        if isinstance(turn, str):
            emit(turn)
        else:
            on_tool({'name': turn[0], 'arguments': turn[1]})
        return GenerationResult(2, .1, 'stop')

    with (patch.object(OllamaRuntime, 'check_model', return_value={'model': 'test', 'digest': 'rev'}),
          patch.object(OllamaRuntime, 'gpu_share', return_value=None),
          patch.object(OllamaRuntime, 'generate', autospec=True, side_effect=generate)):
        app.submit(text, tools)
        app.worker.join(5)
    assert app.job['status'] == 'complete', app.job['error']
    assert not script
    return app.job


@pytest.fixture
def app(tmp_path):
    folders = {'documents': tmp_path / 'documents', 'downloads': tmp_path / 'downloads'}
    for folder in folders.values():
        folder.mkdir()
    (folders['downloads'] / 'beach.jpg').write_bytes(b'\xff\xd8\0\0')
    desktop = Desktop(tmp_path / 'data')
    with (patch('services.agent.files.known_folders', return_value=folders), patch('services.agent.files.drives', return_value=[]),
          patch('services.agent.files.recycle', lambda path: path.unlink())):
        yield desktop
    desktop.close()


JOB = 'do_task', {}
DELETE = JOB, ('find_files', {'name': 'beach'}), ('delete_file', {'file': 'f1'})


def test_a_job_runs_in_one_turn_and_gives_the_result_before_the_insult(app):
    done = talk(app, 'Add milk to my list', JOB, ('add_todo', {'text': 'milk'}), 'Even the cow had a plan.')
    assert done['outputs']['reply'] == 'Added "Milk" to your to-do list. Even the cow had a plan.'
    assert [step['tool'] for step in done['steps']] == ['add_todo'] and 'tool' not in done
    # The next chat must not see it, or he learns to claim work without a tool.
    turns = app.store.conversation(app.conversation)['turns']
    assert all('Milk' not in message.content for message in qwen.build(app.comedian, 'Hello there', turns, ())[0])


def test_only_a_clear_yes_right_after_the_question_deletes(app, tmp_path):
    photo = tmp_path / 'downloads' / 'beach.jpg'
    asked = talk(app, 'Delete the beach photo', *DELETE)
    assert asked['asking'] and asked['outputs']['reply'].endswith(f'in the {files.BIN}? Say yes or no.')
    # Someone says yes in the room, but not to Figgy.
    talk(app, 'yes', 'Yes what?', tools=False)
    assert photo.exists()
    assert talk(app, 'No.', 'Coward.')['outputs']['reply'] == 'Okay, I left that alone. Coward.'
    assert photo.exists()
    talk(app, 'Delete the beach photo', *DELETE)
    talk(app, 'I bought a drum kit', 'Your neighbours wept.')
    talk(app, 'yes', 'Yes to what?')
    assert photo.exists()
    talk(app, 'Delete the beach photo', *DELETE)
    app.waiting = app.waiting[0], 0
    assert 'ran out' in talk(app, 'yes')['outputs']['reply'] and photo.exists()
    talk(app, 'Delete the beach photo', *DELETE)
    assert talk(app, 'Yes, do it.', 'Gone.')['outputs']['reply'].startswith(f'Put beach.jpg in Downloads in the {files.BIN}.')
    assert not photo.exists()


def test_the_owner_name_comes_from_the_settings(app, monkeypatch):
    system = qwen.build(app.comedian, 'Hello.', [], ())[0][0].content
    assert system == qwen.MEAN
    monkeypatch.setenv('FIGGY_OWNER', ' Asha ')
    system = qwen.build(app.comedian, 'Hello.', [], ())[0][0].content
    assert 'You are talking to Asha.' in system and 'Kartik' not in system


def test_a_tool_call_written_as_text_is_not_an_insult():
    class Writes:
        companion_context = 6144

        def generate(self, _messages, _strength, _limit, _cancel, on_text, **_options):
            on_text('Save_note\n{"destination": "journal", "text": "x"}')
            return SimpleNamespace(stop_reason='stop')
        def count_tokens(self, _messages, **_options):
            return 100
    assert qwen.remark(Writes(), 'Make a tag', [], 'Made the journal tag "Music".', threading.Event(), options=GenerationOptions(.8)) == ''


def test_a_tool_call_written_as_text_is_never_said(app):
    written = '(save_note {"destination": "journal", "text": "You finally got through Dune. Everyone knows."})'
    assert talk(app, 'I finally read that long book', written, 'It only took you a decade.')['outputs']['reply'] == 'It only took you a decade.'


@pytest.mark.parametrize('text,job', [('Add a task to call the dentist, due Friday', True), ('put milk on my to-do list for tomorrow', True), ('Add a to-do to call Priya', True),
    ('Remind me to finish the task at 6 pm', False), ('Create a reminder to call home', False), ('Remind me in ten minutes to add salt', False)])
def test_a_task_goes_on_the_list_and_not_to_the_reminders(text, job):
    assert is_job('reminder', text) == job


@pytest.mark.parametrize('text', ['I bought the eggs, tick them off my shopping list', 'I finished Dune, mark it as read', 'Push the library book to Monday',
    'What did I write last week?', 'How many days did I miss this month?', 'What tags do I have?', 'Which books do I still have to read?'])
def test_requests_for_the_lists_and_the_journal_reach_the_tools(text):
    assert qwen.intent(text) == 'request'


@pytest.mark.parametrize('text', ['I finished Dune', 'She marked my exam as failed', 'He pushed me to the edge', 'What did I say wrong?', 'Which books are any good?',
    'I ticked off my mum', 'They crossed the line', 'My boss pushed the meeting to Monday'])
def test_talk_that_sounds_like_the_lists_stays_talk(text):
    assert qwen.intent(text) != 'request'
