"""Checks for the handheld's USB cable link."""
import json
import re
import threading
import time

from scripts import figgy_adpcm
from scripts.figgy_handheld import SKETCH
from scripts.figgy_link import DesktopState
from scripts.figgy_usb import BAUD, Bridge, Splitter, encode
from tests.test_figgy_handheld import DEVICE, listener  # noqa: F401

HEARTBEAT = b'POST /api/device/heartbeat\n{"phase":"idle","timer":null,"stop":null,"finished":null}'


class Cable:
    """Both ends of a pretend cable."""

    def __init__(self):
        self.up, self.down, self.closed = bytearray(), Splitter(), False
        self.answers, self.lock = [], threading.Lock()

    def read(self):
        time.sleep(.002)
        if self.closed:
            raise OSError('unplugged')
        with self.lock:
            data = bytes(self.up[:97])  # odd-sized pieces, as a real port gives
            del self.up[:97]
        return data

    def write(self, data):
        with self.lock:
            self.answers += self.down.feed(data)

    def close(self):
        self.closed = True

    def ask(self, number, payload, noise=b''):
        with self.lock:
            self.up += noise + encode(number, 0, payload)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with self.lock:
                for answer in self.answers:
                    if answer[0] == number:
                        self.answers.clear()
                        return answer[1:]
            time.sleep(.002)
        return None


def test_frames_survive_noise_and_damage():
    splitter = Splitter()
    good = encode(7, 0, b'hello\x00\xf1world')
    damaged = bytearray(good)
    damaged[9] ^= 4
    stream = b'\xff\x00\x81boot\n' + bytes(damaged) + b'log line\n' + good + encode(8, 200) + b'\x00\xf1\x01\x00\x00\xff\xff' + good
    frames = [frame for byte in stream for frame in splitter.feed(bytes([byte]))]
    assert frames == [(7, 0, b'hello\x00\xf1world'), (8, 200, b''), (7, 0, b'hello\x00\xf1world')]
    assert 'log line' in splitter.lines()[-1]


def test_a_whole_conversation_over_the_cable(listener):  # noqa: F811
    link, port = listener
    cable, log = Cable(), []
    bridge = Bridge('127.0.0.1', port, DEVICE, log=log.append, open_port=lambda name: cable, list_ports=lambda: ['COM1'])
    bridge.start()
    try:
        status, body = cable.ask(1, HEARTBEAT, b'\xf0\x00\x81 start-up noise\n')
        assert status == 200 and json.loads(body)['phase']
        link.sync_desktop(DesktopState(phase='idle', ready_for_recording=True))
        blocks = [bytes([n, 0, 241]) * 1300 for n in range(5)]
        offset = 0
        for n, block in enumerate(blocks):
            last = n == 4
            path = f'POST /api/device/clip/0000abcd?offset={offset}&last={int(last)}\n'.encode()
            assert cable.ask(10 + n, path + block, b'a log line\n')[0] == (202 if last else 200)
            offset += len(block)
        assert link.recording[0] == figgy_adpcm.decode(b''.join(blocks))
        wav = b'h' * 44 + bytes(range(256)) * 64
        link.sync_desktop(DesktopState(phase='thinking', activity='a' * 32))
        assert link.publish_audio('a' * 32, wav)
        heard = b''
        for number in range(50, 60):
            path = f'GET /api/device/audio/{"a" * 32}?codec=adpcm&offset={len(heard)}&limit=2048\n'
            status, piece = cable.ask(number, path.encode())
            assert status == 200
            heard += piece
            if len(piece) < 2048:
                break
        assert heard == figgy_adpcm.encode(wav[44:])
        assert cable.ask(70, b'GET /api/phone/status\n')[0] == 400  # only the handheld's own paths
        assert log[:2] == ['[usb] The handheld is connected.', 'a log line']
        bridge.commands.append('status')
        time.sleep(.1)
        assert b'status\n' in cable.down.text
    finally:
        bridge.stopping.set()


def test_the_board_hears_that_figgy_is_closed():
    bridge = Bridge('127.0.0.1', 9, DEVICE)
    assert bridge.ask_figgy(HEARTBEAT) == (503, b'')


def test_both_sides_agree():
    header = (SKETCH / 'usb_link.h').read_text(encoding='utf-8')
    assert int(re.search(r'BAUD = (\d+);', header)[1]) == BAUD
