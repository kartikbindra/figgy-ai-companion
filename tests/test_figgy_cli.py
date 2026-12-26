from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from scripts.figgy_cli import FiggyCLI
from scripts.figgy_voice import plain_text
from services.inference.runtime import GenerationResult
from services.mean.prompt import SYSTEM


class FakeOllama:
    companion_context = 8192
    model = 'figgy-mean'
    messages = None

    def check_model(self):
        return {'model': 'figgy-mean:latest', 'digest': 'fixture'}

    def count_tokens(self, messages):
        return sum(len(message.content) for message in messages)

    def generate(self, messages, strength, max_tokens, cancel, show, *, options, sampling=None):
        self.messages = messages
        show('From Qwen.')
        return GenerationResult(3, .1, 'end')


class FiggyCLITests(unittest.TestCase):
    def test_the_terminal_uses_the_mean_prompt_and_drops_it_in_a_crisis(self):
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as output:
            app = FiggyCLI(Path(folder) / 'test.sqlite3', silent=True)
            app.comedian = FakeOllama()
            self.assertEqual(app.turn('I slept through seven alarms.'), 0)
            self.assertEqual(app.comedian.messages[0].content, SYSTEM)
            turn = app.store.conversation(app.conversation)['turns'][0]
            self.assertEqual(turn['outputs']['reply'], 'From Qwen.')
            self.assertEqual(json.loads(turn['request']['provenance'])['model'], 'figgy-mean:latest')
            app.command('/status')
            app.command('/check')
            with self.assertRaises(ValueError):
                app.command('/persona companion')
            app.comedian.messages = None
            self.assertEqual(app.turn("I don't want to live anymore"), 0)
            self.assertIsNone(app.comedian.messages)
            self.assertIn('14416', output.getvalue())

    def test_speech_replaces_em_dashes_and_preserves_existing_punctuation(self):
        self.assertEqual(plain_text('Wait—now. Go — quickly. Really? — Yes.'), 'Wait; now. Go; quickly. Really? Yes.')
        self.assertEqual(plain_text('Keep the three-year plan.'), 'Keep the three-year plan.')
