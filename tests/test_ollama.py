import io
import json
import socket
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from services.inference.work import GenerationOptions, Message
from services.providers.ollama import OllamaRuntime


class OllamaTests(unittest.TestCase):
    def test_model_probe_requires_exact_installed_model_and_records_digest(self):
        runtime = OllamaRuntime()
        installed = {'models': [{'name': runtime.model + ':latest', 'digest': 'test-digest', 'details': {'quantization_level': 'Q4'}}]}
        ready = {'done': True, 'eval_count': 1, 'done_reason': 'length'}
        with patch('services.providers.ollama.urlopen', side_effect=[io.BytesIO(json.dumps(installed).encode()), io.BytesIO(json.dumps(ready).encode())]) as call:
            runtime._load()
        self.assertEqual(runtime.status()['state'], 'ready')
        self.assertEqual(runtime.status()['model_revision'], 'test-digest')
        self.assertFalse(runtime.status()['capabilities']['activation'])
        self.assertIn('warmed', runtime.status()['message'])
        self.assertEqual(json.loads(call.call_args_list[1].args[0].data)['options']['num_predict'], 1)
        self.assertEqual(json.loads(call.call_args_list[1].args[0].data)['keep_alive'], '15m')
        runtime.status()['profile']['details']['quantization_level'] = 'bad'
        self.assertEqual(runtime.profile['details']['quantization_level'], 'Q4')

    def test_ollama_payload_preserves_roles_limits_and_stream_completion(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        chunks = [{'message': {'content': 'Fixture'}}, {'done': True, 'eval_count': 2, 'done_reason': 'length'}]
        response = io.BytesIO(b'\n'.join(json.dumps(c).encode() for c in chunks))
        outputs = []
        with patch('services.providers.ollama.urlopen', return_value=response) as call:
            result = runtime.generate((Message('system', 'Persona'), Message('user', 'Hello')), 0, 16, threading.Event(), outputs.append)
        payload = json.loads(call.call_args.args[0].data)
        self.assertEqual(payload['messages'][0]['role'], 'system')
        self.assertEqual(payload['options']['num_predict'], 16)
        self.assertEqual(payload['options']['temperature'], 0)
        self.assertEqual(payload['keep_alive'], 0)
        self.assertEqual(outputs, ['Fixture'])
        self.assertEqual(result.tokens, 2)
        self.assertEqual(result.stop_reason, 'length')

    def test_truncated_stream_is_failure_and_activation_is_rejected(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        with patch('services.providers.ollama.urlopen', return_value=io.BytesIO(b'')):
            with self.assertRaisesRegex(RuntimeError, 'without a completion'):
                runtime.generate((Message('user', 'Hello'),), 0, 16, threading.Event(), lambda text: None)
        with self.assertRaisesRegex(ValueError, 'activation'):
            runtime.generate((Message('user', 'Hello'),), .5, 16, threading.Event(), lambda text: None)

    def test_chat_context_and_sampling_do_not_change_following_experiment(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        finish = json.dumps({'done': True, 'eval_count': 1}).encode()
        messages = (Message('user', 'Some conversation. ' * 180),)
        with patch('services.providers.ollama.urlopen', return_value=io.BytesIO(finish)) as call:
            runtime.generate(messages, 0, 64, threading.Event(), lambda text: None,
                             options=GenerationOptions(.7, context_window=8192))
        options = json.loads(call.call_args.args[0].data)['options']
        self.assertEqual(options, {'temperature': .7, 'num_ctx': 8192, 'num_predict': 64, 'top_p': .9, 'top_k': 0, 'seed': -1})
        with patch('services.providers.ollama.urlopen', return_value=io.BytesIO(finish)) as call:
            runtime.generate((Message('user', 'Hello'),), 0, 16, threading.Event(), lambda text: None)
        self.assertEqual(json.loads(call.call_args.args[0].data)['options'], {'temperature': 0, 'seed': 0, 'num_predict': 16, 'num_ctx': 2048})
        with patch('services.providers.ollama.urlopen') as call, self.assertRaisesRegex(ValueError, 'input budget'):
            runtime.generate(messages, 0, 16, threading.Event(), lambda text: None)
        call.assert_not_called()

    def test_gpu_load_error_recovers_once_on_cpu_and_keeps_model_for_next_chat(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        failure = HTTPError('http://localhost', 500, 'Internal Server Error', {},
                            io.BytesIO(json.dumps({'error': 'llama-server process has terminated: CUDA error: shared object initialization failed'}).encode()))
        finish = json.dumps({'message': {'content': 'Recovered'}, 'done': True, 'eval_count': 2, 'done_reason': 'stop'}).encode()
        outputs = []
        with patch('services.providers.ollama.urlopen', side_effect=[failure, io.BytesIO(finish), io.BytesIO(finish)]) as call:
            first = runtime.generate((Message('user', 'Hello'),), 0, 2048, threading.Event(), outputs.append, options=GenerationOptions(.65, context_window=8192))
            second = runtime.generate((Message('user', 'Again'),), 0, 2048, threading.Event(), outputs.append, options=GenerationOptions(.65, context_window=8192))
        payloads = [json.loads(item.args[0].data) for item in call.call_args_list]
        self.assertNotIn('num_gpu', payloads[0]['options'])
        self.assertEqual([p['options']['num_gpu'] for p in payloads[1:]], [0, 0])
        self.assertTrue(all(p['keep_alive'] == '15m' for p in payloads))
        self.assertEqual(outputs, ['Recovered', 'Recovered'])
        self.assertIn('CPU recovery', first.recovery)
        self.assertIn('CPU recovery', second.recovery)
        self.assertEqual(runtime.status()['execution_mode'], 'CPU recovery')

    def test_partial_stream_and_experiment_errors_are_never_retried(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        chunks = [{'message': {'content': 'Partial'}}, {'error': 'CUDA error: shared object initialization failed'}]
        stream = io.BytesIO(b'\n'.join(json.dumps(c).encode() for c in chunks))
        outputs = []
        with patch('services.providers.ollama.urlopen', return_value=stream) as call, self.assertRaisesRegex(RuntimeError, 'CUDA'):
            runtime.generate((Message('user', 'Hello'),), 0, 2048, threading.Event(), outputs.append, options=GenerationOptions(.65, context_window=8192))
        call.assert_called_once()
        self.assertEqual(outputs, ['Partial'])
        self.assertFalse(runtime.cpu_recovery)
        failure = HTTPError('http://localhost', 500, 'Error', {}, io.BytesIO(b'{"error":"CUDA error: shared object initialization failed"}'))
        with patch('services.providers.ollama.urlopen', side_effect=failure) as call, self.assertRaisesRegex(RuntimeError, 'CUDA'):
            runtime.generate((Message('user', 'Hello'),), 0, 16, threading.Event(), lambda text: None)
        call.assert_called_once()
        self.assertFalse(runtime.cpu_recovery)

    def test_server_error_detail_is_preserved_without_retrying_unrelated_errors(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        failure = HTTPError('http://localhost', 500, 'Error', {}, io.BytesIO(b'{"error":"model file is invalid"}'))
        with patch('services.providers.ollama.urlopen', side_effect=failure) as call, self.assertRaisesRegex(RuntimeError, 'model file is invalid'):
            runtime.generate((Message('user', 'Hello'),), 0, 2048, threading.Event(), lambda text: None, options=GenerationOptions(.65, context_window=8192))
        call.assert_called_once()

    def test_long_reply_reserves_output_context_before_sending_request(self):
        runtime = OllamaRuntime()
        runtime.profile = {'model': 'test-only'}
        with patch('services.providers.ollama.urlopen') as call, self.assertRaisesRegex(ValueError, 'input budget'):
            runtime.generate((Message('user', 'x' * 4000),), 0, 4096, threading.Event(), lambda text: None, options=GenerationOptions(.65, context_window=8192))
        call.assert_not_called()

    def test_first_text_and_model_timings_are_recorded(self):
        runtime = OllamaRuntime(); runtime.profile = {'model': 'test-only'}
        chunks = [{'message': {'content': 'First'}}, {'message': {'content': ' words'}},
                  {'done': True, 'eval_count': 10, 'load_duration': 50000000,
                   'prompt_eval_count': 120, 'prompt_eval_duration': 250000000, 'eval_duration': 1000000000}]
        response = io.BytesIO(b'\n'.join(json.dumps(c).encode() for c in chunks))
        with patch('services.providers.ollama.urlopen', return_value=response):
            result = runtime.generate((Message('user', 'Hello'),), 0, 16, threading.Event(), lambda text: None)
        self.assertIsNotNone(result.first_token_seconds)
        self.assertLessEqual(result.first_token_seconds, result.seconds)
        self.assertEqual(result.load_seconds, .05)
        self.assertEqual(result.prompt_tokens, 120)
        self.assertEqual(result.prompt_eval_seconds, .25)
        self.assertEqual(result.tokens_per_second, 10)

    def test_failed_warmup_does_not_advertise_model_ready(self):
        runtime = OllamaRuntime()
        installed = {'models': [{'name': runtime.model + ':latest', 'digest': 'test-digest'}]}
        failure = HTTPError('http://localhost', 500, 'Error', {}, io.BytesIO(b'{"error":"model file is invalid"}'))
        with patch('services.providers.ollama.urlopen', side_effect=[io.BytesIO(json.dumps(installed).encode()), failure]):
            runtime._load()
        self.assertEqual(runtime.status()['state'], 'error')
        self.assertIn('model file is invalid', runtime.status()['message'])

    def test_cancel_ends_the_silent_wait_for_the_first_word(self):
        runtime = OllamaRuntime()
        cancel, closed = threading.Event(), threading.Event()
        with socket.create_server(('127.0.0.1', 0)) as server:
            runtime.host = f'http://127.0.0.1:{server.getsockname()[1]}'
            runtime.profile = {'model': 'test-only'}

            def read_the_prompt_forever():
                client, _ = server.accept()
                with client:
                    client.settimeout(10)
                    while client.recv(65536):
                        cancel.set()
                    closed.set()

            threading.Thread(target=read_the_prompt_forever, daemon=True).start()
            started = time.monotonic()
            result = runtime.generate('Hello.', 0, 8, cancel, lambda _text: None)
        self.assertEqual(result.stop_reason, 'stopped')
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(closed.wait(3))  # so Ollama stops working on it too
