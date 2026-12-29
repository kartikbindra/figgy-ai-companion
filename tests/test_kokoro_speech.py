"""Kokoro voice mapping, validation, and WAV assembly."""
from array import array
import io
import unittest
from unittest.mock import patch
import wave

from services.inference.jobs import JobError
from services.providers import kokoro_speech


class FakeAudio:
    def detach(self):
        return self

    def cpu(self):
        return self

    def clamp(self, _minimum, _maximum):
        return self

    def mul(self, _value):
        return self

    def short(self):
        return self

    def numpy(self):
        return array('h', [0, 1000, -1000])


class FakeResult:
    audio = FakeAudio()


class FakePipeline:
    def __init__(self):
        self.calls = []
        self.loaded = {'am_puck': 10, 'bm_fable': 20, 'am_michael': 30}

    def load_single_voice(self, name):
        return self.loaded[name]

    def __call__(self, text, *, voice, speed):
        self.calls.append((text, voice, speed))
        return [FakeResult(), FakeResult()]


class KokoroSpeechTests(unittest.TestCase):
    def test_selected_personality_mapping_is_exposed(self):
        with patch.object(kokoro_speech, 'available', return_value=True):
            catalog = kokoro_speech.catalog()
        self.assertEqual(catalog['engine'], 'kokoro')
        self.assertEqual({key: voice['id'] for key, voice in catalog['voices'].items()}, {
            'companion': 'af_heart',
            'dark_comedian': 'am_puck',
            'existentialist': 'am_michael',
            'first_principles': 'am_fenrir',
            'ted_mosby': 'bm_fable',
            'homelander': 'am_michael',
        })
        self.assertEqual(catalog['voices']['ted_mosby']['locale'], 'en-GB')

    def test_synthesis_uses_the_mode_voice_and_returns_24khz_pcm(self):
        pipeline = FakePipeline()
        with patch.object(kokoro_speech, 'available', return_value=True), \
                patch.object(kokoro_speech, 'load_pipeline', return_value=pipeline) as load:
            audio = kokoro_speech.synthesize({
                'text': 'Test the selected voice.', 'persona': 'first_principles', 'rate': 1.2})
        load.assert_called_once_with('a')
        self.assertEqual(pipeline.calls, [('Test the selected voice.', 'am_fenrir', 1.2)])
        with wave.open(io.BytesIO(audio), 'rb') as rendered:
            self.assertEqual(rendered.getnchannels(), 1)
            self.assertEqual(rendered.getsampwidth(), 2)
            self.assertEqual(rendered.getframerate(), 24000)
            self.assertEqual(rendered.getnframes(), 6)

    def test_silence_around_the_words_is_shortened(self):
        import numpy as np
        quiet, words = np.full(6000, 40, 'i2'), np.full(2400, 900, 'i2')
        trimmed = kokoro_speech.trim(np.concatenate((quiet, words, quiet, words, quiet, quiet, quiet)))
        # The pause between the words stays. 0.03 s is left before them and 0.3 s after.
        self.assertEqual(len(trimmed), 720 + 2400 + 6000 + 2400 + 7200)
        self.assertEqual(len(kokoro_speech.trim(quiet)), 6000)

    def test_direct_selected_voice_ids_and_invalid_inputs(self):
        pipeline = FakePipeline()
        with patch.object(kokoro_speech, 'available', return_value=True), \
                patch.object(kokoro_speech, 'load_pipeline', return_value=pipeline):
            kokoro_speech.synthesize({'text': 'British test.', 'persona': 'bm_fable'})
        self.assertEqual(pipeline.calls[0][1], 'bm_fable')
        for body in ({'text': 'Hello', 'persona': 'unknown'}, {'text': 'Hello', 'rate': False},
                     {'text': ''}, {'text': 'Hello', 'extra': True}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                kokoro_speech.synthesize(body)

    def test_blends_mix_their_voices_and_use_the_right_accent(self):
        for voice, language, mixed in (('bm_puck_fable', 'b', 15), ('am_puck_michael', 'a', 18)):
            pipeline = FakePipeline()
            with self.subTest(voice=voice), patch.object(kokoro_speech, 'available', return_value=True), \
                    patch.object(kokoro_speech, 'load_pipeline', return_value=pipeline) as load:
                kokoro_speech.synthesize({'text': 'Blend test.', 'persona': voice})
                load.assert_called_once_with(language)
                self.assertEqual(pipeline.calls, [('Blend test.', mixed, 1)])
        self.assertEqual({key: voice['name'] for key, voice in kokoro_speech.catalog()['blends'].items()},
                         {'bm_puck_fable': 'Puck + Fable', 'am_puck_michael': 'Puck + Michael'})

    def test_merging_the_weights_keeps_the_sound(self):
        try:
            import torch
        except ImportError:
            self.skipTest('The voice extra is not installed.')
        layer = torch.nn.utils.weight_norm(torch.nn.Conv1d(2, 3, 3))
        model, sound = torch.nn.Sequential(layer, torch.nn.ReLU()), torch.randn(1, 2, 20)
        before = model(sound)
        kokoro_speech.merge_weights(model)
        self.assertFalse(hasattr(layer, 'weight_g'))
        self.assertTrue(torch.allclose(before, model(sound), atol=1e-6))

    def test_missing_runtime_reports_setup_error(self):
        with patch.object(kokoro_speech, 'available', return_value=False), self.assertRaises(JobError) as error:
            kokoro_speech.synthesize({'text': 'Hello'})
        self.assertEqual(error.exception.status, 503)
        self.assertIn('Kokoro', str(error.exception))


if __name__ == '__main__':
    unittest.main()
