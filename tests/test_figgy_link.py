"""Exercise the desktop and phone listeners with a simulated handheld."""
from base64 import b64encode
from io import BytesIO
import os
import socket
import subprocess
import sys
import time
import wave

from fastapi.testclient import TestClient
import httpx

from scripts.figgy_desktop import create_app
from scripts.figgy_link import FiggyLink, MAX_RECORDING
from scripts.figgy_phone import create_phone_app


ORIGIN = 'http://127.0.0.1:8798'
DESKTOP = {'X-Figgy-Token': 'private-desktop-key'}
PHONE_KEY, DEVICE_KEY = 'PhoneExample12345678901234', 'DeviceExample12345678901234'
PHONE = {'Authorization': f'Bearer {PHONE_KEY}'}
DEVICE = {'Authorization': f'Bearer {DEVICE_KEY}'}
PCM = {**DEVICE, 'Content-Type': 'application/octet-stream'}
ACTIVITY, NEXT_ACTIVITY = '9' * 32, 'a' * 32


def phone_client(link):
    return TestClient(create_phone_app(link, phone_token=PHONE_KEY, device_token=DEVICE_KEY))


def test_handheld_timer_recovers_after_offline_and_phone_keys_are_scoped():
    now = 1000
    link = FiggyLink(lambda: 'First Principles', clock=lambda: now)
    client = phone_client(link)
    assert 'class="phone-link" hidden' not in client.get('/').text
    assert 'connect-src \'self\'' in client.get('/').headers['content-security-policy']
    assert client.get('/timer.js').status_code == 200
    assert client.get('/api/bootstrap', headers=PHONE).status_code == 404
    assert client.get('/api/phone/status', headers=DEVICE).status_code == 401
    assert client.post('/api/device/heartbeat', headers=PHONE, json={'phase': 'idle'}).status_code == 401
    assert client.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'invalid'}).status_code == 422
    assert client.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'x' * 1024}).status_code == 413

    heartbeat = {'phase': 'idle', 'timer': {'kind': 'pomodoro', 'phase': 'focus', 'paused': False, 'remaining': 1500}}
    assert client.post('/api/device/heartbeat', headers=DEVICE, json=heartbeat).json()['phase'] == 'offline'
    now += 3
    status = client.get('/api/phone/status', headers=PHONE).json()
    assert status['persona'] == 'First Principles'
    assert status['device']['timer']['remaining'] == 1497
    assert status['desktop'] == {'online': False, 'phase': 'offline', 'timer': None}
    now += 29
    assert client.get('/api/phone/status', headers=PHONE).json()['device'] == {'online': False, 'phase': 'offline', 'timer': None}
    heartbeat['timer']['remaining'] = 1468
    assert client.post('/api/device/heartbeat', headers=DEVICE, json=heartbeat).status_code == 200
    assert client.get('/api/phone/status', headers=PHONE).json()['device']['timer']['remaining'] == 1468


def test_handheld_recording_and_reply_audio_use_existing_desktop_voice_routes(tmp_path, monkeypatch):
    desktop_app = create_app(tmp_path, ORIGIN, 'private-desktop-key', enable_link=True)
    desktop = TestClient(desktop_app, base_url=ORIGIN, headers=DESKTOP)
    phone = phone_client(desktop_app.state.link)
    frames = b'\x01\x00' * 3200
    monkeypatch.setattr('scripts.figgy_desktop.whisper_speech.transcribe',
                        lambda pcm: 'Figgy, start a Pomodoro.' if pcm == frames else '')
    wav = BytesIO()
    with wave.open(wav, 'wb') as writer:
        writer.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
        writer.writeframes(b'\x01\x00' * 100)
    monkeypatch.setattr('scripts.figgy_desktop.kokoro_speech.synthesize', lambda _body: wav.getvalue())

    def sync(phase, **fields):
        return desktop.post('/api/link/sync', json={'phase': phase, **fields}).json()

    assert desktop.get('/api/bootstrap').json()['handheldLink']
    assert desktop.post('/api/link/sync', json={'phase': 'idle'}, headers={'Origin': 'http://other.test'}).status_code == 403
    assert phone.post('/api/device/recording', headers=PCM, content=frames).status_code == 409
    assert phone.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'listening'}).status_code == 200
    assert sync('idle', ready_for_recording=True)['device_online']
    assert phone.post('/api/device/recording', headers=PCM, content=b'x').status_code == 400
    assert phone.post('/api/device/recording', headers=PCM, content=b'x' * (MAX_RECORDING + 1)).status_code == 413
    assert phone.post('/api/device/recording', headers=PCM, content=frames).status_code == 202
    assert phone.post('/api/device/recording', headers=PCM, content=frames).status_code == 409
    recording = sync('idle', ready_for_recording=True)['recording']
    assert recording == b64encode(frames).decode()
    assert sync('thinking', activity=ACTIVITY)['recording'] is None
    assert desktop.post('/api/microphone', json={'audio': recording}).json()['text'] == 'Figgy, start a Pomodoro.'
    assert desktop.post('/api/speech', json={'text': 'Timer started.', 'device_activity': ACTIVITY}).status_code == 204
    assert sync('idle')['device_activity'] == ACTIVITY
    heartbeat = phone.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'speaking'}).json()
    assert heartbeat['audio'] == ACTIVITY
    audio_url = f'/api/device/audio/{ACTIVITY}'
    assert phone.get(audio_url, headers=PHONE).status_code == 401
    assert phone.get(audio_url, headers=DEVICE).content == wav.getvalue()
    assert phone.post('/api/phone/stop', headers=PHONE, json={'activity': ACTIVITY}).json() == {'requested': True}
    assert phone.get(audio_url, headers=DEVICE).status_code == 404
    stopped = phone.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'idle', 'finished': ACTIVITY}).json()
    assert stopped['stop'] == ACTIVITY and stopped['audio'] is None
    assert sync('thinking', activity=NEXT_ACTIVITY)['stop'] == ACTIVITY
    assert phone.get('/api/phone/status', headers=PHONE).json()['activity'] == NEXT_ACTIVITY
    assert phone.post('/api/device/heartbeat', headers=DEVICE, json={'phase': 'idle', 'stop': NEXT_ACTIVITY}).json()['stop'] == NEXT_ACTIVITY
    assert phone.post('/api/phone/stop', headers=PHONE, json={'activity': ACTIVITY}).status_code == 409


def test_owned_desktop_starts_the_private_and_phone_listeners(tmp_path):
    with socket.socket() as desktop_socket, socket.socket() as phone_socket:
        desktop_socket.bind(('127.0.0.1', 0))
        phone_socket.bind(('127.0.0.1', 0))
        desktop_port = desktop_socket.getsockname()[1]
        phone_port = phone_socket.getsockname()[1]

    env = {**os.environ, 'FIGGY_DESKTOP_TOKEN': DESKTOP['X-Figgy-Token'],
           'FIGGY_PHONE_TOKEN': PHONE_KEY, 'FIGGY_DEVICE_TOKEN': DEVICE_KEY,
           'FIGGY_LINK_HOST': '127.0.0.1', 'FIGGY_LINK_PORT': str(phone_port),
           'FIGGY_LINK_CERT': '', 'FIGGY_LINK_KEY': ''}
    # Skip model warmup while starting the same owned server that Electron uses.
    launcher = ('from unittest.mock import patch\n'
                'from scripts.figgy_desktop import main\n'
                'with patch("scripts.figgy_desktop.find_spec", return_value=None), '
                'patch("scripts.figgy_desktop.kokoro_speech.available", return_value=False):\n'
                '    main()\n')
    with subprocess.Popen([sys.executable, '-c', launcher, '--owned', '--port', str(desktop_port),
                           '--data-dir', str(tmp_path)], env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE) as process, httpx.Client(timeout=.7, trust_env=False) as http:
        try:
            desktop = f'http://127.0.0.1:{desktop_port}'
            phone = f'http://127.0.0.1:{phone_port}'
            for _ in range(80):
                assert process.poll() is None, process.stderr.read().decode(errors='replace')
                try:
                    if http.get(desktop + '/health', headers=DESKTOP).is_success and http.get(phone + '/').is_success:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(.1)
            else:
                raise AssertionError('Figgy listeners did not start')

            assert http.get(phone + '/api/bootstrap', headers=PHONE).status_code == 404
            assert http.get(desktop + '/health', headers=PHONE).status_code == 403
            assert http.post(desktop + '/api/link/sync', headers=DESKTOP, json={'phase': 'thinking',
                             'activity': ACTIVITY}).status_code == 200
            assert http.get(phone + '/api/phone/status', headers=PHONE).json()['activity'] == ACTIVITY
            assert http.post(phone + '/api/phone/stop', headers=PHONE, json={'activity': ACTIVITY}).is_success
            assert http.post(desktop + '/api/link/sync', headers=DESKTOP, json={'phase': 'thinking',
                             'activity': ACTIVITY}).json()['stop'] == ACTIVITY
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
        assert process.returncode == 0, process.stderr.read().decode(errors='replace')
