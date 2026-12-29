"""Checks for the ESP32 handheld sketch's PC side."""
from array import array
import http.client
import io
import json
import math
import re
import socket
import threading
import time
import wave
from pathlib import Path

import pytest
import uvicorn

from scripts import figgy_adpcm
from scripts.figgy_handheld import SKETCH, load_keys, update_secrets
from scripts.figgy_desktop import MAX_MIC_BYTES
from scripts.figgy_link import LIVE_SECONDS, MAX_RECORDING, DesktopState, FiggyLink
from scripts.figgy_phone import create_phone_app

ROOT = Path(__file__).resolve().parents[1]
DEVICE = 'd' * 24
IDLE = b'{"phase":"idle","timer":null,"stop":null,"finished":null}'


@pytest.fixture
def listener():
    link = FiggyLink(lambda: 'Companion')
    app = create_phone_app(link, phone_token='p' * 24, device_token=DEVICE)
    server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
        thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(.01)
        yield link, port
        server.should_exit = True
        thread.join(5)


def heartbeat(port):
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    client.request('POST', '/api/device/heartbeat', IDLE,
                   {'Authorization': f'Bearer {DEVICE}', 'Content-Type': 'application/json'})
    return client.getresponse().status


def send_block(port, clip, offset, data, last=False, client=None):
    """Send one block exactly as sendBlock() in the sketch does."""
    client = client or http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    client.request('POST', f'/api/device/clip/{clip}?offset={offset}&last={int(last)}', data,
                   {'Authorization': f'Bearer {DEVICE}', 'Content-Type': 'audio/x-ima-adpcm'})
    response = client.getresponse()
    response.read()
    return response.status


def test_clip_survives_drops_repeats_and_a_busy_desktop(listener):
    link, port = listener
    assert heartbeat(port) == 200
    blocks = [bytes([n]) * 2048 for n in range(20)]
    for n, block in enumerate(blocks):
        with socket.create_connection(('127.0.0.1', port), timeout=3) as broken:  # a connection lost halfway
            broken.sendall(f'POST /api/device/clip/0000abcd?offset={n * 2048}&last=0 HTTP/1.1\r\nHost: x\r\n'
                           f'Authorization: Bearer {DEVICE}\r\nContent-Length: 2048\r\n\r\n'.encode() + block[:700])
        for _ in range(2 if n % 3 == 0 else 1):  # the board repeats a block when the answer is lost
            assert send_block(port, '0000abcd', n * 2048, block) == 200
    end = len(blocks) * 2048
    assert link.recording is None
    assert send_block(port, '0000abcd', end, b'\7' * 500, last=True) == 409  # no desktop is listening yet
    link.sync_desktop(DesktopState(phase='idle', ready_for_recording=True))
    assert send_block(port, '0000abcd', end, b'\7' * 500, last=True) == 202
    assert link.recording[0] == figgy_adpcm.decode(b''.join(blocks) + b'\7' * 500)
    link.recording = None
    assert send_block(port, '0000abcd', end, b'\7' * 500, last=True) == 202  # the first 202 was lost
    assert link.recording is None  # so the same words are not answered twice


def test_late_copies_of_old_blocks_do_not_damage_a_clip(listener):
    link, port = listener
    heartbeat(port)
    link.sync_desktop(DesktopState(phase='idle', ready_for_recording=True))
    a, b, c = (bytes([n]) * 2048 for n in (1, 2, 3))
    assert send_block(port, '000000aa', 0, a) == 200  # a clip the board gave up on
    assert send_block(port, '000000bb', 0, a) == 200
    assert send_block(port, '000000bb', 2048, b) == 200
    assert send_block(port, '000000bb', 0, a) == 200  # late copy of this clip's first block
    send_block(port, '000000aa', 0, a)  # late copy from the older clip
    assert send_block(port, '000000bb', 4096, c, last=True) == 202
    assert link.recording[0] == figgy_adpcm.decode(a + b + c)
    send_block(port, '000000bb', 2048, b)
    assert link.clip[0] is None  # nothing restarts after delivery


def test_clip_blocks_are_checked(listener):
    _link, port = listener
    assert send_block(port, '0000abcd', 2048, b'\1' * 2048) == 410  # the PC restarted partway through
    assert send_block(port, 'not-hex!', 0, b'\1' * 2048) == 400
    assert send_block(port, '0000abcd', -1, b'\1') == 400
    assert send_block(port, '0000abcd', 0, b'\1' * 4097) == 413


def test_sketch_limits_fit_the_listener(listener):
    link, port = listener
    sketch = (SKETCH / 'figgy_handheld.ino').read_text(encoding='utf-8')
    seconds = int(re.search(r'MAX_RECORDING = MIC_RATE / 2 \* (\d+);', sketch)[1])
    grace = int(re.search(r'LINK_GRACE_MS = USB_LINK \? \d+ : (\d+);', sketch)[1])
    assert seconds < MAX_RECORDING / 32000 and MAX_RECORDING <= MAX_MIC_BYTES
    assert grace <= LIVE_SECONDS * 1000  # both sides ride out the same gap
    heartbeat(port)
    link.sync_desktop(DesktopState(phase='idle', ready_for_recording=True))
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    total = seconds * 8000
    for offset in range(0, total, 4096):  # one kept-open connection, as on the board
        last = offset + 4096 >= total
        status = send_block(port, '00000001', offset, bytes(min(4096, total - offset)), last, client)
        assert status == (202 if last else 200)
    assert len(link.recording[0]) == total * 4


def test_plain_pcm_still_works(listener):
    link, port = listener
    heartbeat(port)
    link.sync_desktop(DesktopState(phase='idle', ready_for_recording=True))
    client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
    client.request('POST', '/api/device/recording', b'\1\0' * 512,
                   {'Authorization': f'Bearer {DEVICE}', 'Content-Type': 'application/octet-stream'})
    assert client.getresponse().status == 202
    assert link.recording[0] == b'\1\0' * 512


def test_compressed_audio_keeps_the_sound():
    samples = array('h', (int(9000 * math.sin(n / 9) + 3000 * math.sin(n / 2.3)) for n in range(8001)))
    packed = figgy_adpcm.encode(samples.tobytes())
    assert len(packed) == 4001
    heard = array('h', figgy_adpcm.decode(packed))[:8001]
    noise = sum((a - b) ** 2 for a, b in zip(samples[200:], heard[200:]))
    assert noise * 100 < sum(a * a for a in samples[200:])  # at least 20 dB of signal over noise


def wav_of(frames):
    with io.BytesIO() as buffer:
        with wave.open(buffer, 'wb') as output:
            output.setparams((1, 2, 24000, 0, 'NONE', 'not compressed'))
            output.writeframes(frames)
        return buffer.getvalue()


def test_a_reply_plays_while_its_later_sentences_are_written(listener):
    link, port = listener
    heartbeat(port)
    name = 'b' * 32
    link.sync_desktop(DesktopState(phase='thinking', activity=name))
    tone = array('h', (int(9000 * math.sin(n / 9)) for n in range(6000))).tobytes()

    def fetch(query):
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        client.request('GET', f'/api/device/audio/{name}{query}', headers={'Authorization': f'Bearer {DEVICE}'})
        response = client.getresponse()
        return response.status, response.read()

    assert link.publish_audio(name, wav_of(tone[:8000]), more=True)
    first = fetch('?codec=adpcm&offset=0&limit=2048')
    assert first[0] == 206 and len(first[1]) == 2000  # play this, more is coming
    assert fetch('?codec=adpcm&offset=2000&limit=2048') == (206, b'')
    assert fetch('?codec=adpcm&offset=0&limit=1000') == (200, first[1][:1000])  # a full piece never means the end
    assert fetch('?codec=adpcm&offset=0')[0] == fetch('')[0] == 503  # the Wi-Fi sketch asks for all of it, so it waits
    assert link.publish_audio(name, wav_of(tone[8000:]), more=True)
    second = fetch('?codec=adpcm&offset=2000&limit=2048')
    assert second[0] == 206 and first[1] + second[1] == figgy_adpcm.encode(tone)  # no click at the join
    assert link.end_audio(name) and not link.end_audio('c' * 32)
    assert fetch('?codec=adpcm&offset=3000&limit=2048') == (200, b'')
    assert fetch('?codec=adpcm') == (200, figgy_adpcm.encode(tone))
    assert fetch('') == (200, wav_of(tone))


def test_the_board_reports_when_the_reply_was_first_heard(listener):
    link, port = listener

    def beat(first_sound):
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        client.request('POST', '/api/device/heartbeat', json.dumps({**json.loads(IDLE), 'first_sound': first_sound}),
                       {'Authorization': f'Bearer {DEVICE}', 'Content-Type': 'application/json'})
        return client.getresponse().status

    assert beat({'activity': 'b' * 32, 'ms': 2750}) == 200
    assert link.sync_desktop(DesktopState(phase='idle'))['first_sound'].ms == 2750
    assert beat({'activity': 'b' * 32, 'ms': -1}) == beat({'activity': 'x', 'ms': 1}) == 422
    assert heartbeat(port) == 200 and link.sync_desktop(DesktopState(phase='idle'))['first_sound'] is None


def test_reply_can_be_compressed(listener):
    link, port = listener
    heartbeat(port)
    wav = wav_of(b'\5\0' * 1000)
    link.sync_desktop(DesktopState(phase='thinking', activity='a' * 32))
    assert link.publish_audio('a' * 32, wav)
    packed = figgy_adpcm.encode(wav[44:])
    for query, expected in (('', wav), ('?codec=adpcm', packed), ('?codec=adpcm&offset=300', packed[300:]),  # resumed
                            ('?codec=adpcm&offset=300&limit=200', packed[300:500]),
                            (f'?codec=adpcm&offset={len(packed)}&limit=200', b'')):
        client = http.client.HTTPConnection('127.0.0.1', port, timeout=3)
        client.request('GET', '/api/device/audio/' + 'a' * 32 + query, headers={'Authorization': f'Bearer {DEVICE}'})
        assert client.getresponse().read() == expected


def test_sketch_uses_the_tested_button_and_timer_code():
    for name in ('state.c', 'state.h'):
        assert (SKETCH / name).read_text() == (ROOT / 'firmware' / 'main' / name).read_text()


def test_secrets_keep_the_wifi_lines(tmp_path):
    (tmp_path / 'secrets.example.h').write_text((SKETCH / 'secrets.example.h').read_text())
    assert update_secrets('http://10.0.0.2:8799', 'a' * 32, tmp_path) == (True, False)
    target = tmp_path / 'secrets.h'
    target.write_text(target.read_text().replace('your-wifi-name', 'Home').replace('your-wifi-password', r'p\\1"'))
    assert update_secrets('http://10.0.0.2:8799', 'a' * 32, tmp_path) == (False, True)
    assert update_secrets('http://10.0.0.3:8799', 'a' * 32, tmp_path) == (True, True)
    assert r'p\\1"' in target.read_text() and '10.0.0.3' in target.read_text()


def test_keys_are_reused(tmp_path):
    keys = load_keys(tmp_path / 'handheld.json')
    assert keys == load_keys(tmp_path / 'handheld.json')
    assert keys['phone'] != keys['device'] and len(keys['device']) == 32
