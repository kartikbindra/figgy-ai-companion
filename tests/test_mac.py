"""Figgy on a Mac. The parts that need a real Mac run only there, and the rest also runs on Linux or everywhere."""
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from scripts import figgy_usb
from services import mac
from services.agent import files


MAC = sys.platform == 'darwin'
not_windows = pytest.mark.skipif(sys.platform == 'win32', reason='Windows has its own way')
real_mac = pytest.mark.skipif(not MAC, reason='needs a real Mac')


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setattr(files, 'drives', lambda: [tmp_path.parent / 'disk'])
    for name in ('Documents', 'Movies', 'Library', '.ssh'):
        (tmp_path / name).mkdir()
    return tmp_path


@not_windows
def test_only_his_own_files_and_other_disks_can_be_changed(home):
    for path in ('/etc/hosts', '/usr/bin/new', '/System/Library/x', '/Applications/Safari.app', '/', '/Users/Shared/x', home.parent / 'someone/file.txt',
                 home / 'Library/Preferences/x.plist', home / 'Applications/x.app', home / '.zshrc', home / '.ssh/config', home / 'code/.git/hooks/pre-commit',
                 home / 'Documents/../Library/x', home / 'Documents/../../../../etc/hosts'):
        assert files.system(Path(path)), path
    for path in (home / 'Documents/notes.txt', home / 'Movies/trip.mov', home / 'new.txt', home.parent / 'disk/backup.txt'):
        assert not files.system(path), path


@not_windows
def test_a_link_does_not_open_a_closed_folder(home):
    (home / 'Documents/shortcut').symlink_to(home / 'Library')
    assert files.system(home / 'Documents/shortcut/x.plist')


def test_a_mac_ignores_capitals_and_has_two_names_for_a_folder(home, monkeypatch):
    monkeypatch.setattr(files, 'MAC', True)
    assert files.inside(str(home / 'LIBRARY' / 'x'), home / 'Library')
    if not files.WINDOWS:
        assert files.system(home / 'library/x') and files.system(Path('/System/Volumes/Data/usr/bin/x'))
        assert files.inside('/System/Volumes/Data' + str(home / 'Library'), home / 'Library')
        assert not files.system(Path(str(home).upper()) / 'DOCUMENTS/notes.txt')


@not_windows
def test_named_folders_and_other_disks(home):
    assert files.known_folders()['documents'] == home / 'Documents'
    if MAC:
        assert files.known_folders()['videos'] == home / 'Movies'


def test_delete_asks_macos_and_believes_only_what_it_sees(tmp_path, monkeypatch):
    note, asked = tmp_path / "it's odd.txt", []
    note.write_text('x')

    def script(code, *values, **_options):
        asked.append((code, values))
        if len(asked) == 3:
            note.unlink()
        return SimpleNamespace(returncode=int(len(asked) == 1))
    monkeypatch.setattr(files, 'MAC', True)
    monkeypatch.setattr(mac, 'script', script)
    for _ in range(2):  # First it refuses, then it says yes and does nothing.
        with pytest.raises(ValueError, match='did not move'):
            files.recycle(note)
    files.recycle(note)
    assert asked == [(mac.TRASH, (str(note),))] * 3


@real_mac
def test_the_real_trash_takes_a_file():
    # A file of the test's own, in the real home folder, because the Trash belongs to it.
    note = Path.home() / f'figgy-trash-test-{os.getpid()} "it\'s".txt'
    note.write_text('Figgy made this to test the Trash.')
    files.recycle(note)
    assert not note.exists()
    with pytest.raises(ValueError):
        files.recycle(note)


def test_spotify_says_what_to_do_when_the_mac_refuses(monkeypatch):
    from scripts.figgy_desktop import JobError, control_spotify_mac
    answers = {'ok\n': None, 'no-session\n': 'Start a track'}
    for said, words in answers.items():
        monkeypatch.setattr(mac, 'script', lambda *_values, said=said: SimpleNamespace(returncode=0, stdout=said, stderr=''))
        if words is None:
            control_spotify_mac('play')
        else:
            with pytest.raises(JobError, match=words):
                control_spotify_mac('play')
    for problem, words in (('Not authorized to send Apple events to Spotify. (-1743)', 'Automation'), ('Something else', 'did not accept')):
        monkeypatch.setattr(mac, 'script', lambda *_values, problem=problem: SimpleNamespace(returncode=1, stdout='', stderr=problem))
        with pytest.raises(JobError, match=words):
            control_spotify_mac('next')


@real_mac
def test_spotify_that_is_not_open_stays_closed():
    done = mac.script(mac.SPOTIFY, 'play')
    assert (done.returncode, done.stdout.strip()) == (0, 'no-session'), done.stderr
    assert subprocess.run(['pgrep', '-x', 'Spotify'], capture_output=True).returncode == 1


@not_windows
def test_the_serial_port_carries_every_byte_both_ways(monkeypatch):
    """A pretend cable from the system. It has no speed and no reset line, so those two steps are only recorded."""
    import fcntl
    import termios
    board, computer = os.openpty()
    real, steps = fcntl.ioctl, []

    def ioctl(handle, request, *rest):
        if request in (figgy_usb.MacPort.SET_SPEED, termios.TIOCMBIC):
            return steps.append((request, rest))
        return real(handle, request, *rest)
    monkeypatch.setattr(fcntl, 'ioctl', ioctl)
    name = os.ttyname(computer)
    port = figgy_usb.open_port(name)
    os.close(computer)
    try:
        assert steps[-1][0] == termios.TIOCMBIC and len(steps) == 1 + MAC
        every = bytes(range(256))
        os.write(board, every)
        heard = b''
        while len(heard) < 256:
            heard += port.read()
        assert heard == every and port.read() == b''
        # More than the cable holds at once, taken off slowly at the other end.
        sent, got = every * 80, bytearray()

        def take():
            while len(got) < len(sent):
                got.extend(os.read(board, 500))
        reader = threading.Thread(target=take, daemon=True)
        reader.start()
        port.write(sent)
        reader.join(5)
        assert bytes(got) == sent
        with pytest.raises(OSError, match='stopped accepting'):
            port.write(every * 4000)  # Nobody takes this.
    finally:
        port.close()
        os.close(board)
    port.close()  # Twice does no harm.
    with pytest.raises(OSError):
        figgy_usb.open_port('/dev/cu.nothing-here')


@not_windows
def test_an_unplugged_cable_is_noticed(monkeypatch):
    import fcntl
    import termios
    real = fcntl.ioctl
    monkeypatch.setattr(fcntl, 'ioctl', lambda handle, request, *rest: None if request in (figgy_usb.MacPort.SET_SPEED, termios.TIOCMBIC) else real(handle, request, *rest))
    board, computer = os.openpty()
    port = figgy_usb.open_port(os.ttyname(computer))
    os.close(computer)
    os.close(board)
    with pytest.raises(OSError):
        for _ in range(5):
            port.read()
    port.close()


@not_windows
def test_a_mac_lists_ports_without_looking_in_the_registry():
    assert all(name.startswith('/dev/cu.') for name in figgy_usb.usb_ports())
