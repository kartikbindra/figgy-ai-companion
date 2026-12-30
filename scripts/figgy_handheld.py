"""Start Figgy Desktop with the handheld link on, and keep the ESP32 sketch's settings in step."""
import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
from pathlib import Path

from scripts.figgy_usb import Bridge
from services.home import FIGGY_DIR, ROOT

SKETCH = ROOT / 'firmware' / 'arduino' / 'figgy_handheld'
KEYS = FIGGY_DIR / 'handheld.json'
DESKTOP = ROOT / 'apps' / 'figgy-desktop'
ELECTRON = 'Electron.app/Contents/MacOS/Electron' if sys.platform == 'darwin' else 'electron.exe'


def lan_address():
    """Return this computer's address on the local network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(('192.0.2.1', 9))
        except OSError:  # no network, which the USB cable does not need
            return '127.0.0.1'
        return probe.getsockname()[0]


def load_keys(path=KEYS):
    """Reuse the pairing keys, so the board does not need a new upload every launch."""
    if path.is_file():
        keys = json.loads(path.read_text(encoding='utf-8'))
        if keys.get('phone') and keys.get('device'):
            return keys
    keys = {'phone': secrets.token_hex(16), 'device': secrets.token_hex(16)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keys), encoding='utf-8')
    return keys


def update_secrets(url, token, sketch=SKETCH):
    """Write the PC's address and key, leaving the Wi-Fi lines alone. Return (changed, has_wifi)."""
    target = sketch / 'secrets.h'
    before = target.read_text(encoding='utf-8') if target.is_file() else None
    text = before or (sketch / 'secrets.example.h').read_text(encoding='utf-8')
    for name, value in (('FIGGY_URL', url), ('FIGGY_DEVICE_TOKEN', token)):
        line = f'#define {name} "{value}"'
        text, count = re.subn(rf'(?m)^#define {name} .*$', lambda _match: line, text)
        if not count:
            text = text.rstrip() + '\n' + line + '\n'
    if text != before:
        target.write_text(text, encoding='utf-8')
    return text != before, '"your-wifi-name"' not in text


def forward_commands(bridge):
    for line in sys.stdin:
        bridge.commands.append(line.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', help="this computer's LAN address, if the detected one is wrong")
    parser.add_argument('--port', type=int, default=8799)
    parser.add_argument('--wifi', action='store_true', help='the sketch was uploaded with USB_LINK = false')
    parser.add_argument('--serial-port', help="the handheld's port, such as COM11 or /dev/cu.usbserial-0001, if it is not found")
    parser.add_argument('--setup-only', action='store_true', help='write the Wi-Fi settings to secrets.h without opening Figgy')
    args, extra = parser.parse_known_args()
    host = args.host or lan_address()
    url = f'http://{host}:{args.port}'
    keys = load_keys()
    if args.wifi or args.setup_only:
        changed, has_wifi = update_secrets(url, keys['device'])
        print(f'The handheld connects to {url}')
        if not has_wifi:
            print(f'Type your Wi-Fi name and password into {SKETCH / "secrets.h"}, then upload the sketch.')
        elif changed:
            print('The address or key changed, so upload the sketch again.')
    if args.setup_only:
        return 0
    electron = DESKTOP / 'node_modules' / 'electron' / 'dist' / ELECTRON
    if not electron.is_file():
        print('Electron is not installed. See apps/figgy-desktop/README.md.', file=sys.stderr)
        return 1
    environment = {**os.environ, 'FIGGY_LINK_HOST': host, 'FIGGY_LINK_PORT': str(args.port),
                   'FIGGY_PHONE_TOKEN': keys['phone'], 'FIGGY_DEVICE_TOKEN': keys['device']}
    if not args.wifi:
        bridge = Bridge(host, args.port, keys['device'], serial_port=args.serial_port,
                        log=lambda line: print(line, flush=True))
        bridge.start()
        threading.Thread(target=forward_commands, args=(bridge,), daemon=True).start()
        print('Using the USB cable. Type status, test or talk here to control the handheld.', flush=True)
    print('Figgy Desktop is open. Closing its window ends this command.', flush=True)
    return subprocess.call([str(electron), *extra, str(DESKTOP)], env=environment)


if __name__ == '__main__':
    raise SystemExit(main())
