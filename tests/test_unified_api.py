"""Exercise real ASGI routes, SQLite transactions, worker lifecycle and SSE."""
import json
import asyncio
from pathlib import Path
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient
from services.api.app import create_app
from services.inference.runtime import GenerationResult
from services.personality.compose import Personality
from services.storage.store import Store


class TestRuntime:
    def __init__(self, blocking=False, activation=True):
        self.model_lock = threading.RLock()
        self.release = threading.Event()
        self.entered = threading.Event()
        self.calls = []
        self.recipes = []
        self.blocking, self.activation = blocking, activation
        self.state = 'ready'

    def status(self):
        return {'state': self.state, 'model_id': 'test-only', 'max_input_tokens': 768,
                'capabilities': {'activation': self.activation}, 'profile': {'hash': 'test'}}

    def count_tokens(self, messages):
        return sum(len(m.content.split()) for m in messages) + 10

    def generate(self, messages, strength, max_tokens, cancel, on_text, recipe_id=None, *, options=None):
        self.recipes.append(recipe_id)
        self.calls.append((messages, strength, max_tokens, options))
        self.entered.set()
        on_text('Test fixture response.')
        if self.blocking:
            self.release.wait(3)
        return GenerationResult(4, .01, 'stopped' if cancel.is_set() else 'end')


class UnifiedTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / 'state.sqlite3'
        self.runtime = TestRuntime()
        self.app = create_app(runtime=self.runtime, database=self.path)
        self.client_context = TestClient(self.app, base_url='http://127.0.0.1:8791')
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.runtime.release.set()
        self.client_context.__exit__(None, None, None)
        self.directory.cleanup()

    def conversation(self):
        response = self.client.post('/api/v2/conversations', json={})
        self.assertEqual(response.status_code, 201)
        return response.json()['id']

    def turn(self, identifier, message='Hello.', key='test-turn-key'):
        return self.client.post(f'/api/v2/conversations/{identifier}/turns', json={'message': message}, headers={'Idempotency-Key': key})

    def done(self, identifier):
        for _ in range(200):
            response = self.client.get(f'/api/v2/jobs/{identifier}')
            result = response.json()
            if result['status'] in ('complete', 'stopped', 'failed'):
                return result
            time.sleep(.005)
        self.fail('Worker did not finish.')

    def test_chat_is_structured_persistent_and_idempotent(self):
        identifier = self.conversation()
        response = self.turn(identifier, 'My name is Ada.')
        self.assertEqual(response.status_code, 202, response.text)
        result = self.done(response.json()['id'])
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(self.runtime.calls[0][0][0].role, 'system')
        self.assertEqual(self.runtime.calls[0][0][-1].role, 'user')
        self.assertEqual(self.runtime.calls[0][1], 0)
        self.assertEqual(self.turn(identifier, 'My name is Ada.').json()['id'], result['id'])
        self.assertEqual(len(self.runtime.calls), 1)
        self.assertEqual(self.turn(identifier, 'Different input.').status_code, 409)
        self.assertEqual(self.client.get('/api/v2/memories').json()['memories'][0]['content'], 'Name: Ada')
        memory = self.client.get('/api/v2/memories').json()['memories'][0]
        self.assertEqual(self.client.delete(f"/api/v2/memories/{memory['id']}").status_code, 200)
        self.assertEqual(self.client.get('/api/v2/memories').json()['memories'], [])
        persisted = Store(self.path).conversation(identifier)
        self.assertEqual(persisted['turns'][0]['outputs']['reply'], 'Test fixture response.')

    def test_memory_learning_and_cross_conversation_recall_are_visible_in_job_snapshots(self):
        first = self.conversation()
        learned = self.done(self.turn(first, 'Do you even stop asking questions?').json()['id'])
        self.assertGreater(learned['memory_update']['learned_count'], 0)
        self.assertTrue(learned['memory_update']['enabled'])
        status = self.client.get('/api/v2/memories/status').json()
        self.assertEqual(status['counts']['preference'], 1)
        other = self.conversation()
        recalled = self.done(self.turn(other, 'Good morning.', key='another-conversation-key').json()['id'])
        context = json.loads(recalled['request']['provenance'])['context']
        self.assertGreater(len(context['memory_ids']), 0)
        self.assertIn('fewer follow-up questions', self.runtime.calls[-1][0][0].content)
        with self.app.state.store.connect() as db:
            self.assertGreater(db.execute("SELECT use_count FROM memories WHERE key='preference:questions'").fetchone()[0], 0)

    def test_frozen_settings_and_conversation_reservation_survive_stop(self):
        self.runtime.blocking = True
        identifier = self.conversation()
        other = self.conversation()
        first = self.turn(identifier).json()
        self.assertTrue(self.runtime.entered.wait(1))
        self.assertEqual(self.turn(identifier, key='second-key-123').status_code, 409)
        settings = Personality.parse({'persona': 'existentialist'}).document()
        self.assertEqual(self.client.put(f'/api/v2/conversations/{identifier}/settings', json=settings).status_code, 200)
        self.assertEqual(json.loads(first['request']['provenance'])['settings']['persona'], 'dark_comedian')
        second = self.turn(other, key='other-key-123').json()
        self.client.delete(f"/api/v2/jobs/{first['id']}")
        self.assertEqual(self.turn(identifier, key='third-key-123').status_code, 409)
        self.assertEqual(len(self.runtime.calls), 1)
        self.runtime.release.set()
        self.assertEqual(self.done(first['id'])['status'], 'stopped')
        self.done(second['id'])
        self.assertEqual(self.client.get('/api/v2/memories').json()['memories'], [])
        next_turn = self.turn(identifier, key='fourth-key-123').json()
        self.done(next_turn['id'])
        messages = self.runtime.calls[-1][0]
        self.assertIn('Existentialist', messages[0].content)
        self.assertEqual(len(messages), 2)  # stopped turn excluded from history

    def test_four_conditions_share_one_queue_and_do_not_write_memory(self):
        response = self.client.post('/api/v2/experiments', json={'prompt': 'My name is Fixture.', 'settings': {'strength': .25}}, headers={'Idempotency-Key': 'experiment-key'})
        self.assertEqual(response.status_code, 202, response.text)
        job = self.done(response.json()['id'])
        self.assertEqual(list(job['outputs']), ['baseline', 'prompt', 'activation', 'combined'])
        self.assertEqual([call[1] for call in self.runtime.calls], [0, 0, .25, .25])
        self.assertEqual([call[0][0].role for call in self.runtime.calls], ['user', 'system', 'user', 'system'])
        self.assertEqual(self.runtime.calls[0][0], self.runtime.calls[2][0])
        self.assertEqual(self.runtime.calls[1][0], self.runtime.calls[3][0])
        self.assertEqual(self.client.get('/api/v2/memories').json()['memories'], [])
        self.assertEqual(self.client.get('/api/v2/conversations').json()['conversations'], [])
        events = self.client.get(f"/api/v2/jobs/{job['id']}/events")
        self.assertIn('event: snapshot', events.text)
        self.assertIn('"status": "complete"', events.text)
        self.assertEqual(self.app.state.manager.jobs[job['id']].subscribers, 0)

    def test_chat_sampling_and_preferences_are_persisted_but_experiments_remain_greedy(self):
        identifier = self.conversation()
        settings = Personality.parse({'preferences': 'Keep jokes occasional.', 'temperature': .8}).document()
        self.assertEqual(self.client.put(f'/api/v2/conversations/{identifier}/settings', json=settings).status_code, 200)
        chat = self.done(self.turn(identifier).json()['id'])
        self.assertEqual(chat['status'], 'complete')
        self.assertEqual(self.runtime.calls[0][3].temperature, .8)
        self.assertIn('Keep jokes occasional.', self.runtime.calls[0][0][0].content)
        metadata = json.loads(chat['request']['provenance'])
        self.assertTrue(metadata['decoding']['do_sample'])
        self.assertLessEqual(metadata['context']['used'], metadata['context']['budget'])
        restored = Store(self.path).conversation(identifier)
        self.assertEqual(restored['settings']['preferences'], settings['preferences'])
        self.assertEqual(restored['settings']['temperature'], .8)
        experiment = self.client.post('/api/v2/experiments', json={'prompt': 'Hello', 'settings': {**settings, 'max_tokens': 128}}, headers={'Idempotency-Key': 'greedy-experiment'})
        result = self.done(experiment.json()['id'])
        self.assertEqual(result['status'], 'complete')
        self.assertTrue(all(call[3].temperature == 0 for call in self.runtime.calls[1:]))
        self.assertFalse(json.loads(result['request']['provenance'])['decoding']['do_sample'])

    def test_companion_long_allowance_does_not_expand_experiment_limits(self):
        identifier = self.conversation()
        self.assertEqual(self.client.get(f'/api/v2/conversations/{identifier}').json()['settings']['max_tokens'], 2048)
        settings = Personality.parse({'max_tokens': 4096}).document()
        self.assertEqual(self.client.put(f'/api/v2/conversations/{identifier}/settings', json=settings).status_code, 200)
        chat = self.done(self.turn(identifier).json()['id'])
        self.assertEqual(chat['request']['max_tokens'], 4096)
        experiment = self.client.post('/api/v2/experiments', json={'prompt': 'Hello', 'settings': settings}, headers={'Idempotency-Key': 'long-experiment'})
        self.assertEqual(experiment.status_code, 400)

    def test_legacy_output_presets_upgrade_once_without_losing_conversations(self):
        identifier = self.conversation()
        legacy = Personality.parse({'max_tokens': 128, 'preferences': 'Keep it natural.'}).document()
        with self.app.state.store.connect() as db:
            db.execute('UPDATE conversations SET settings=? WHERE id=?', (json.dumps(legacy), identifier))
            db.execute('PRAGMA user_version=1')
        migrated = Store(self.path)
        settings = migrated.conversation(identifier)['settings']
        self.assertEqual(settings['max_tokens'], 2048)
        self.assertEqual(settings['preferences'], 'Keep it natural.')
        migrated.settings(identifier, {**settings, 'max_tokens': 512})
        self.assertEqual(Store(self.path).conversation(identifier)['settings']['max_tokens'], 512)

    def test_context_rejection_does_not_reserve_a_turn(self):
        identifier = self.conversation()
        response = self.turn(identifier, 'long ' * 790)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(len(self.app.state.manager.jobs), 0)
        self.assertEqual(self.turn(identifier, 'Fits now.').status_code, 202)

    def test_http_policy_and_validation(self):
        self.assertEqual(self.client.get('/api/runtime', headers={'Host': 'attacker.example'}).status_code, 403)
        self.assertEqual(self.client.post('/api/runtime/load', json={}, headers={'Origin': 'https://example.com'}).status_code, 403)
        self.assertEqual(self.client.post('/api/runtime/load', content='{}').status_code, 415)
        self.assertEqual(self.client.post('/api/runtime/load', json={'x': 'z' * 33000}).status_code, 413)
        self.assertEqual(self.client.post('/api/runtime/load', content='[]', headers={'Content-Type': 'application/json'}).status_code, 400)
        self.assertEqual(self.client.post('/api/runtime/load', json={'device': {}}).status_code, 400)
        self.assertIn("frame-ancestors 'none'", self.client.get('/api/runtime').headers['Content-Security-Policy'])
        self.assertEqual(self.client.get('/%2e%2e/%2e%2e/pyproject.toml').status_code, 404)

    def test_edge_voice_routes_return_live_catalog_metadata_and_mp3(self):
        async def chunks():
            yield {'type': 'WordBoundary'}
            yield {'type': 'audio', 'data': b'mp3-part-1'}
            yield {'type': 'audio', 'data': b'mp3-part-2'}

        edge = SimpleNamespace(
            list_voices=AsyncMock(return_value=[
                {'ShortName': 'en-US-GuyNeural', 'Locale': 'en-US'},
                {'ShortName': 'hi-IN-SwaraNeural', 'Locale': 'hi-IN'},
                {'ShortName': 'iu-Latn-CA-SiqiniqNeural', 'Locale': 'iu-Latn-CA'},
            ]),
            Communicate=Mock(return_value=SimpleNamespace(stream=chunks)),
        )
        with patch('services.providers.edge_speech.edge_tts_module', return_value=edge):
            voices = self.client.get('/api/v2/voice/options')
            self.assertEqual(voices.json()['voices'], [
                {'id': 'en-US-GuyNeural', 'name': 'Guy', 'locale': 'en-US', 'suggested_for': 'Dark Comedian'},
                {'id': 'hi-IN-SwaraNeural', 'name': 'Swara', 'locale': 'hi-IN', 'suggested_for': None},
                {'id': 'iu-Latn-CA-SiqiniqNeural', 'name': 'Siqiniq', 'locale': 'iu-Latn-CA', 'suggested_for': None},
            ])
            response = self.client.post('/api/v2/voice/synthesize', json={
                'text': '  A short preview. ', 'voice': 'iu-Latn-CA-SiqiniqNeural', 'rate': 1.25, 'pitch': -10,
            })
            self.assertEqual(response.headers['content-type'], 'audio/mpeg')
            self.assertIn("media-src 'self' blob:", response.headers['content-security-policy'])
            self.assertEqual(response.content, b'mp3-part-1mp3-part-2')
            edge.Communicate.assert_called_once_with('A short preview.', 'Microsoft Server Speech Text to Speech Voice (iu-Latn-CA, SiqiniqNeural)',
                rate='+25%', pitch='-10Hz', connect_timeout=8, receive_timeout=10)
            reply = self.client.post('/api/v2/voice/synthesize', json={'text': 'A spoken reply.'})
            self.assertEqual(reply.status_code, 200)
            self.assertEqual(edge.Communicate.call_args.args[1],
                             'Microsoft Server Speech Text to Speech Voice (en-GB, RyanNeural)')
        self.assertEqual(self.runtime.calls, [])

    def test_local_voice_routes_report_availability_and_return_wav(self):
        with patch('services.providers.kokoro_speech.available', return_value=True), \
                patch('services.providers.kokoro_speech.synthesize', return_value=b'RIFF-test-wav') as local, \
                patch('services.providers.edge_speech.synthesize', new_callable=AsyncMock) as online:
            catalog = self.client.get('/api/v2/voice/local').json()
            self.assertTrue(catalog['available'])
            self.assertEqual(catalog['engine'], 'kokoro')
            self.assertEqual(catalog['model'], 'hexgrad/Kokoro-82M')
            self.assertEqual(catalog['voices']['companion'], {
                'id': 'af_heart', 'name': 'Heart', 'locale': 'en-US', 'rate': 1, 'available': True})
            self.assertEqual(catalog['voices']['existentialist']['id'], 'am_michael')
            self.assertEqual(catalog['voices']['first_principles']['id'], 'am_fenrir')
            self.assertEqual(catalog['voices']['ted_mosby']['id'], 'bm_fable')
            self.assertEqual(catalog['voices']['homelander']['id'], 'am_michael')
            self.assertEqual(len(catalog['voices']), 6)
            body = {'text': 'A completed reply.', 'rate': 1.25, 'persona': 'existentialist'}
            response = self.client.post('/api/v2/voice/local', json=body)
            self.assertEqual(response.headers['content-type'], 'audio/wav')
            self.assertEqual(response.content, b'RIFF-test-wav')
            local.assert_called_once_with(body)
            online.assert_not_called()
        with patch('services.providers.kokoro_speech.available', return_value=False):
            self.assertFalse(self.client.get('/api/v2/voice/local').json()['available'])
            self.assertEqual(self.client.post('/api/v2/voice/local', json=body).status_code, 503)
            self.assertEqual(self.client.post('/api/v2/voice/local', json={**body, 'rate': False}).status_code, 400)
            self.assertEqual(self.client.post('/api/v2/voice/local', json={**body, 'persona': 'unknown'}).status_code, 400)

    def test_edge_voice_rejects_invalid_and_cross_origin_requests_before_provider(self):
        with patch('services.providers.edge_speech.edge_tts_module') as provider:
            for input in ({'text': '', 'voice': 'en-US-GuyNeural'}, {'text': 'Preview', 'voice': 'other'},
                          {'text': 'Preview', 'voice': 'en-US-GuyNeural', 'pitch': 31}):
                response = self.client.post('/api/v2/voice/synthesize', json=input)
                self.assertEqual(response.status_code, 400, response.text)
            response = self.client.post('/api/v2/voice/synthesize',
                json={'text': 'Preview', 'voice': 'en-US-GuyNeural'}, headers={'Origin': 'https://outside.example'})
            self.assertEqual(response.status_code, 403)
            provider.assert_not_called()

    def test_unsupported_activation_is_rejected(self):
        self.runtime.activation = False
        response = self.client.post('/api/v2/experiments', json={'prompt': 'Hello', 'settings': {'strength': .5}}, headers={'Idempotency-Key': 'experiment-key'})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.post('/api/comparisons', json={'prompt': 'Hello'}, headers={'Idempotency-Key': 'original-key'}).status_code, 400)

    def test_v1_comparison_contract_still_works(self):
        response = self.client.post('/api/comparisons', json={'prompt': 'Hello'}, headers={'Idempotency-Key': 'original-key'})
        result = self.done(response.json()['id'])
        self.assertEqual(result['schema_version'], 1)
        self.assertEqual(set(result['outputs']), {'original', 'remix'})

    def test_selected_activation_personality_reaches_comparison_and_chat(self):
        recipes = self.client.get('/api/recipes').json()['recipes']
        self.assertEqual(len(recipes), 14)
        response = self.client.post('/api/comparisons', json={'prompt': 'Hello', 'recipe_id': 'qwen-poet-v1'}, headers={'Idempotency-Key': 'poet-key-123'})
        job = self.done(response.json()['id'])
        self.assertEqual(job['request']['recipe_id'], 'qwen-poet-v1')
        self.assertEqual(self.runtime.recipes, ['qwen-poet-v1', 'qwen-poet-v1'])
        identifier = self.conversation()
        settings = Personality.parse({'activation_recipe': 'qwen-oracle-v1', 'strength': .25}).document()
        self.client.put(f'/api/v2/conversations/{identifier}/settings', json=settings)
        job = self.done(self.turn(identifier).json()['id'])
        self.assertEqual(self.runtime.recipes[-1], 'qwen-oracle-v1')
        self.assertEqual(json.loads(job['request']['provenance'])['activation_recipe']['components'], [[5, 4530, -1]])
        response = self.client.post('/api/v2/experiments', json={'prompt': 'Hello', 'settings': {**settings, 'max_tokens': 128}}, headers={'Idempotency-Key': 'oracle-experiment'})
        job = self.done(response.json()['id'])
        self.assertEqual(self.runtime.recipes[-4:], ['qwen-oracle-v1'] * 4)
        self.assertEqual([leg['strength'] for leg in job['request']['legs']], [0, 0, .25, .25])
        self.assertEqual(self.client.post('/api/comparisons', json={'prompt': 'Hello', 'recipe_id': 'unknown'}).status_code, 400)

    def test_personality_validation(self):
        for weights in ({'bad': 1}, {'dark_comedian': -1}, {'dark_comedian': float('nan')}, {'dark_comedian': 0}, {'dark_comedian': True}):
            with self.assertRaises(ValueError):
                Personality.parse({'fusion': weights})
        settings = Personality.parse({'fusion': {'dark_comedian': .6, 'existentialist': .2}})
        self.assertAlmostEqual(dict(settings.fusion)['dark_comedian'], .75)

    def test_partial_output_is_checkpointed_and_marked_interrupted_on_restart(self):
        self.runtime.blocking = True
        identifier = self.conversation()
        job = self.turn(identifier).json()
        self.assertTrue(self.runtime.entered.wait(1))
        with self.app.state.manager.condition:
            snapshot = self.app.state.manager.snapshot(self.app.state.manager.jobs[job['id']])
            self.app.state.store.checkpoint(snapshot)
        # Simulate recovery reading a prior process's unfinalized turn.
        recovered = Store(self.path).conversation(identifier)['turns'][0]
        self.assertEqual(recovered['status'], 'interrupted')
        self.assertEqual(recovered['outputs']['reply'], 'Test fixture response.')

    def test_sse_generator_releases_subscription_on_disconnect(self):
        from services.api.app import stream
        self.runtime.blocking = True
        identifier = self.conversation()
        job = self.turn(identifier).json()
        class Request:
            headers = {}
            query_params = {}
            async def is_disconnected(self):
                return False
        async def check():
            response = stream(Request(), self.app.state.manager, job['id'])
            await anext(response.body_iterator)
            self.assertEqual(self.app.state.manager.jobs[job['id']].subscribers, 1)
            await response.body_iterator.aclose()
            self.assertEqual(self.app.state.manager.jobs[job['id']].subscribers, 0)
        asyncio.run(check())
        self.assertEqual(self.turn(identifier, key='overlap-after-disconnect').status_code, 409)


if __name__ == '__main__':
    unittest.main()
