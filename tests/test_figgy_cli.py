from contextlib import contextmanager, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts.figgy_cli import FiggyCLI, VILLAIN_MODEL, uses_villain
from scripts.figgy_voice import plain_text
from services.inference.runtime import GenerationResult
from services.personality.compose import Personality
from services.providers.codex_companion import CodexCompanion


class FakeCodex(CodexCompanion):
    messages = None

    @contextmanager
    def connect(self):
        yield self

    def generate(self, messages, show):
        self.messages = messages
        show('From Luna.')
        return 'From Luna.', {}


class FakeOllama:
    companion_context = 8192
    messages = None

    def check_model(self):
        return {'model': VILLAIN_MODEL + ':latest', 'digest': 'fixture'}

    def status(self):
        return {'companion_context_window': self.companion_context, 'companion_input_budget': self.companion_context}

    def count_tokens(self, messages):
        return CodexCompanion().count_tokens(messages)

    def generate(self, messages, strength, max_tokens, cancel, show, *, options, sampling=None):
        self.messages = messages
        show('From Qwen.')
        return GenerationResult(3, .1, 'end')


class FiggyCLITests(unittest.TestCase):
    def test_villain_routes_locally_and_its_history_and_memories_stay_local(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            app = FiggyCLI(Path(folder) / 'test.sqlite3', silent=True)
            app.provider = FakeCodex()
            app.villain = FakeOllama()
            app.change(persona='homelander')
            self.assertEqual(app.turn('I live in Testville.'), 0)
            self.assertIsNone(app.provider.messages)
            self.assertIn('would rather be feared than ignored', app.villain.messages[0].content)
            self.assertIn('Avoid em dashes', app.villain.messages[0].content)
            self.assertIn('Testville', str(app.store.memories()))

            app.change(persona='existentialist')
            self.assertEqual(app.turn('What do you know about me?'), 0)
            self.assertNotIn('Testville', str(app.provider.messages))
            self.assertNotIn('From Qwen', str(app.provider.messages))
            turns = app.store.conversation(app.conversation)['turns']
            provenance = [json.loads(turn['request']['provenance']) for turn in turns]
            self.assertEqual([item['provider'] for item in provenance], ['ollama', 'codex'])

    def test_the_default_comedian_uses_its_own_prompt_on_local_qwen(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as output:
            app = FiggyCLI(Path(folder) / 'test.sqlite3', silent=True)
            app.provider, app.comedian = FakeCodex(), FakeOllama()
            self.assertEqual(app.settings().persona, 'dark_comedian')
            self.assertEqual(app.turn('I slept through seven alarms.'), 0)
            self.assertIsNone(app.provider.messages)
            self.assertIn('cold, intelligent and merciless', app.comedian.messages[0].content)
            self.assertNotIn('Tools:', app.comedian.messages[0].content)
            app.comedian.messages = None
            self.assertEqual(app.turn("I don't want to live anymore"), 0)
            self.assertIsNone(app.comedian.messages)
            self.assertIn('14416', output.getvalue())

    def test_only_a_full_villain_selection_routes_to_qwen(self):
        self.assertTrue(uses_villain(Personality.parse({'fusion': {'homelander': 1}})))
        self.assertFalse(uses_villain(Personality.parse({'persona': 'homelander', 'fusion': {'dark_comedian': 1}})))
        self.assertFalse(uses_villain(Personality.parse({'fusion': {'homelander': 2, 'dark_comedian': 1}})))

    def test_speech_replaces_em_dashes_and_preserves_existing_punctuation(self):
        self.assertEqual(plain_text('Wait—now. Go — quickly. Really? — Yes.'), 'Wait; now. Go; quickly. Really? Yes.')
        self.assertEqual(plain_text('Keep the three-year plan.'), 'Keep the three-year plan.')
