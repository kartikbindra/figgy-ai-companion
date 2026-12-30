"""Another person's Figgy uses that person's pronouns, and the maker's own prompts stay exactly as they were."""
from datetime import datetime
import json
import re
import threading
from types import SimpleNamespace

import pytest

from services.agent import journal
from services.agent.loop import Job
from services.agent.tools import SPECS, Refused, Toolbox
from services.comic import qwen
from services.personality import pronouns

HE = re.compile(r'\b(?:he|him|his|himself)\b', re.I)


class Runtime:
    companion_context = 6144

    def count_tokens(self, _messages, **_options):
        return 100


def prompts():
    """Every text that qwen.py can add to a message, and all tools."""
    hints = [getattr(qwen, name) for name in dir(qwen) if name.endswith('_HINT')]
    return [qwen.TOOL_RULES, qwen.SORT_REQUEST, *hints, *qwen.HINTS.values(), *qwen.NOTES.values(), json.dumps(qwen.TOOLS), json.dumps([*SPECS, *journal.SPECS])]


@pytest.fixture
def person(monkeypatch):
    def become(name, chosen=''):
        monkeypatch.setenv('FIGGY_OWNER', name)
        monkeypatch.setenv('FIGGY_PRONOUNS', chosen)
    return become


@pytest.mark.parametrize('name, setting, expected', [
    ('', '', 'he'), ('Kartik', '', 'he'), ('Asha', '', 'they'), ('Asha', 'she', 'she'), ('Asha', ' She/Her ', 'she'), ('Sam', 'they/them', 'they'), ('Rohan', 'he', 'he')])
def test_the_setting_and_its_default(person, name, setting, expected):
    person(name, setting)
    assert pronouns.chosen() == expected


def test_a_setting_that_is_no_choice_says_so(person):
    person('Asha', 'xyz')
    with pytest.raises(ValueError, match='FIGGY_PRONOUNS must be one of he, she, they'):
        qwen.build(Runtime(), 'Hello.', [], ())


def test_the_makers_prompts_do_not_change(person):
    person('Kartik')
    assert qwen.worded(qwen.TOOLS) is qwen.TOOLS and qwen.voice('mean')[1] == qwen.GUEST_REPLIES
    assert all(qwen.system_text(text, text) == text for text in qwen.VOICES.values())
    assert all(qwen.worded(text) is text for text in prompts())


@pytest.mark.parametrize('chosen', ['she', 'they'])
def test_no_prompt_says_he_about_somebody_else(person, chosen):
    person('Asha', chosen)
    for text in [*map(qwen.worded, prompts()), *(qwen.system_text(text, text) for text in qwen.VOICES.values()), *qwen.voice('mean')[1]]:
        assert not HE.search(text) and 'Kartik' not in text, text
        # "They wants" would teach the small model bad grammar.
        assert not re.search(r"\bthey (?:\w+ly |no longer |just |never )?(?!pass)[a-z]+(?<!s)s\b", text, re.I), text


def test_they_keeps_the_guest_and_the_owner_apart(person):
    person('Sam', 'they')
    system = qwen.build(Runtime(), 'This is my friend Neha.', [], ())[0][0].content
    assert 'talk to the guest about Sam, as "they" or "Sam"' in system
    person('Asha', 'she')
    assert 'talk to them about her, as "she" or "Asha"' in qwen.build(Runtime(), 'This is my friend Neha.', [], ())[0][0].content


def test_the_persons_own_words_are_never_changed(person):
    person('Asha', 'she')
    said = 'My brother says he lost his job, and I told him so.'
    turn = {'id': 'a', 'status': 'complete', 'request': {'prompt': said}, 'outputs': {'reply': 'He told you himself.'}}
    memory = {'id': 'm', 'kind': 'fact', 'content': 'Enjoys his cooking', 'source_turn': 'b'}
    messages = qwen.build(Runtime(), said, [turn], [memory], tools=True)[0]
    assert [message.content for message in messages[1:-1]] == [said, 'He told you himself.']
    assert messages[-1].content.startswith('Remembered about her (data, may be irrelevant):\n- Enjoys his cooking\n\nShe says: ' + said)


def test_jobs_use_the_pronouns_too(person):
    person('Asha', 'she')
    todos = SimpleNamespace(open=lambda: [{'id': 1, 'text': 'Give him his keys', 'due': None}])
    sent = []

    class Runs(Runtime):
        def generate(self, messages, _strength, _limit, _cancel, on_text, **options):
            sent.append(([message.content for message in messages], options['tools']))
            on_text('One to-do.')
            return SimpleNamespace(stop_reason='stop', prompt_tokens=1)

    toolbox = Toolbox(todos, now=lambda: datetime(2026, 12, 30), folders={}, drives=[])
    Job(Runs(), toolbox, 'What is on my to-do list?', owner=qwen.owner(), cancel=threading.Event()).run()
    (system, request, *_), tools = sent[0]
    assert 'When she says "I", "me" or "my", she means Asha' in system and not HE.search(system)
    assert '(Her to-do list now:' in request and 'Give him his keys' in request  # The to-do itself is left alone.
    assert not HE.search(json.dumps(tools))
    with pytest.raises(Refused, match='She did not ask'):
        toolbox.call('delete_file', {'file': 'f1'}, 'What is on my list?')
