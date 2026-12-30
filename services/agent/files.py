"""Files on the whole computer: finding, reading, and changes that can be taken back."""
import ctypes
import os
from pathlib import Path
import re
import string
import subprocess
import sys
import time
import unicodedata
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from services import mac
from services.home import FIGGY_DIR, ROOT


WINDOWS, MAC = os.name == 'nt', sys.platform == 'darwin'
SYSTEM, BIN = ('Windows', 'Recycle Bin') if WINDOWS else ('macOS', 'Trash')  # What he calls them.
SEARCH_SECONDS = 8
MAX_BYTES = 2_000_000
TEXT = {'.txt', '.md', '.csv', '.log', '.json', '.ini', '.toml', '.yaml', '.yml', '.xml', '.html', '.css', '.js', '.py', '.tex',
        '.c', '.h', '.cpp', '.ino', '.java', '.sql', '.srt', '.rtf', ''}
PLAIN = {'.txt', '.md', '.csv'}
DOCUMENTS = PLAIN | {'.docx', '.rtf', '.tex'}
# These start something when they are opened, so making one needs a yes.
RUNS = {'.exe', '.bat', '.cmd', '.com', '.ps1', '.vbs', '.vbe', '.js', '.jse', '.wsf', '.hta', '.msi', '.reg', '.lnk', '.url', '.scr', '.py', '.pyw'}
# Big folders of machine files. A search enters them only when one is named.
CLUTTER = {'appdata', 'node_modules', '__pycache__', '$recycle.bin', 'windows', 'program files', 'program files (x86)', 'programdata',
           'system volume information', 'recovery', 'site-packages', *(['library'] if MAC else [])}
# On a Mac these are folders that look like one file. Looking inside finds only their parts, and macOS may ask him for permission.
PACKAGES = ('.app', '.photoslibrary', '.musiclibrary', '.tvlibrary', '.bundle', '.framework') if MAC else ()
ONLINE_ONLY = 0x1000 | 0x400000  # Kept in OneDrive. Reading one downloads it, so a search leaves it alone.
ONLINE_ONLY_MAC = 0x40000000  # The same for iCloud Drive.
WINDOWS_FOLDERS = {'desktop': 'Desktop', 'documents': 'Personal', 'pictures': 'My Pictures', 'music': 'My Music', 'videos': 'My Video',
                   'downloads': '{374DE290-123F-4565-9164-39C4925E467B}'}


def known_folders():
    """The folders people name, wherever Windows or OneDrive has put them."""
    home = Path.home()
    folders = {'home': home, **{name: home / name.capitalize() for name in WINDOWS_FOLDERS}}
    if MAC:
        folders['videos'] = home / 'Movies'
    if WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders') as key:
                for name, value in WINDOWS_FOLDERS.items():
                    try:
                        folders[name] = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
                    except OSError:
                        pass
        except OSError:
            pass
    return {name: path for name, path in folders.items() if path.is_dir()}


def drives():
    if not WINDOWS:
        # Other disks. The Mac's own disk holds nothing of his outside his home folder, and is a link here.
        return [disk for disk in Path('/Volumes').glob('*') if disk.is_dir() and not disk.is_symlink()]
    return [Path(f'{letter}:\\') for letter in string.ascii_uppercase if os.path.isdir(f'{letter}:\\')]


def plain(path):
    """The path without links, and on a Mac in one spelling, because its disk ignores capitals and has two names for some folders."""
    path = Path(path).resolve()
    if not MAC:
        return path
    return Path(re.sub(r'^/system/volumes/data(?=/|$)', '', unicodedata.normalize('NFC', str(path)).casefold()) or '/')


def inside(path, folder):
    try:
        return plain(path).is_relative_to(plain(folder))
    except OSError:
        return False


def private(path):
    """Figgy's own passwords and tokens. No job needs them."""
    return inside(path, FIGGY_DIR) or inside(path, ROOT) and any(part.startswith(('.env', '.neuron-dj')) for part in map(str.lower, Path(path).parts)) or Path(path).name.lower() == 'figgy.sqlite3'


def system(path):
    """The system, installed programs and their settings. Jobs may look, but never write there."""
    if not WINDOWS:
        # A Mac does not list its system folders, so only his own files and other disks are open.
        if inside(path, home := Path.home()):
            first, *rest = plain(path).relative_to(plain(home)).parts or ['']
            return first.lower() in ('library', 'applications') or any(part.startswith('.') for part in (first, *rest))
        return not any(inside(path, disk) for disk in drives())
    roots = [os.environ.get(name) for name in ('SystemRoot', 'ProgramFiles', 'ProgramFiles(x86)', 'ProgramData')]
    return any(root and inside(path, root) for root in roots)


def words(text):
    return [word for word in re.findall(r'[a-z0-9]+', text.lower()) if len(word) > 1]


SMALL_WORDS = {'the', 'an', 'my', 'of', 'in', 'on', 'to', 'for', 'and', 'or', 'is', 'it', 'at', 'by', 'with', 'about'}


def stems(text):
    """The words that matter, without common endings, so that "booking" finds "book"."""
    found = [word for word in words(text) if word not in SMALL_WORDS] or words(text)
    return [re.sub(r'(?:ing|ed|es|s)$', '', word) if len(word) > 5 else re.sub(r's$', '', word) if len(word) > 3 else word for word in found]


MONTHS = {'january', 'february', 'march', 'april', 'june', 'july', 'august', 'september', 'october', 'november', 'december'}


def named(word, name):
    """Whether a file name holds a word. "October" also finds invoice_oct.txt, but not doctor.txt."""
    return word in name or word in MONTHS and not {word[:3], word[:4]}.isdisjoint(re.split(r'[^a-z]+', name))


def walk(roots, deadline):
    """Every file below the roots, nearest first. Yields None when the time is up."""
    seen, queue = set(), list(roots)
    start = {os.path.normcase(str(root)) for root in roots}
    while queue:
        folder = queue.pop(0)
        key = os.path.normcase(str(folder))
        if key in seen:
            continue
        seen.add(key)
        if time.monotonic() > deadline:
            yield None
            return
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        if entry.is_dir():
                            if os.path.normcase(entry.path) in start or not (entry.name.startswith('.') or entry.name.lower() in CLUTTER or entry.name.lower().endswith(PACKAGES)):
                                queue.append(entry.path)
                            yield entry
                        else:
                            yield entry
                    except OSError:
                        continue
        except OSError:
            continue


def find(query, roots, *, seconds=SEARCH_SECONDS, limit=8):
    """Files and folders whose name holds the words. Return the best matches and whether the search was cut short."""
    wanted = words(query)
    suffix = Path(query.strip()).suffix.lower()
    found, cut = [], False
    for entry in walk(roots, time.monotonic() + seconds):
        if entry is None:
            cut = True
            break
        name = entry.name.lower()
        hits = sum(named(word, name) for word in wanted)
        if not wanted or not hits or private(entry.path):
            continue
        try:
            changed = entry.stat().st_mtime
        except OSError:
            continue
        found.append((name == query.strip().lower(), hits / len(wanted), bool(suffix) and name.endswith(suffix), changed, entry.path))
    best = max((hits for _, hits, *_ in found), default=0)
    found = sorted((item for item in found if item[1] == best), reverse=True)
    return [Path(item[-1]) for item in found[:limit]], len(found), cut


def find_nearest(query, places, *, seconds=SEARCH_SECONDS):
    """Search one group of folders after another, and stop at the first that has the whole name."""
    best, deadline = ([], 0, False), time.monotonic() + seconds
    for roots in places:
        found = find(query, roots, seconds=deadline - time.monotonic())
        if found[0] and all(named(word, found[0][0].name.lower()) for word in words(query)):
            return found
        best = (best if best[0] else found)[:2] + (found[2],)
    return best


def search_text(query, roots, *, seconds=SEARCH_SECONDS, limit=6):
    """Lines in readable files that hold every word of the query. Documents come before code, and new ones before old."""
    wanted, found, candidates = stems(query), [], []
    if not wanted:
        return [], False
    deadline, cut = time.monotonic() + seconds, False
    for entry in walk(roots, deadline - seconds / 2):
        if entry is None:
            cut = True
            break
        suffix = os.path.splitext(entry.name)[1].lower()
        try:
            if suffix not in TEXT | {'.docx'} or entry.is_dir():
                continue
            details = entry.stat()
        except OSError:
            continue
        if details.st_size <= MAX_BYTES and not (getattr(details, 'st_file_attributes', 0) & ONLINE_ONLY or getattr(details, 'st_flags', 0) & ONLINE_ONLY_MAC):
            candidates.append((suffix in DOCUMENTS, details.st_mtime, entry.path))
    for document, _, path in sorted(candidates, reverse=True):
        if found and not document:
            break  # His documents have it, so there is no need to go through the code.
        if time.monotonic() > deadline:
            return found, True
        path = Path(path)
        try:
            text = contents(path)
        except (OSError, ValueError):
            continue
        low = text.lower()
        if not all(word in low for word in wanted) or private(path):
            continue
        lines = [line.strip() for line in text.splitlines()]
        line = next((line for line in lines if all(word in line.lower() for word in wanted)), None) or next((line for line in lines if wanted[0] in line.lower()), '')
        found.append((path, line[:160]))
        if len(found) == limit:
            break
    return found, cut


def read(path):
    """The text of a file. Raise ValueError when it holds none that can be read."""
    if private(path):
        raise ValueError("That is one of Figgy's own private files.")
    return contents(path)


def contents(path):
    if path.stat().st_size > MAX_BYTES:
        raise ValueError('The file is too large to read.')
    if path.suffix.lower() == '.docx':
        try:
            with ZipFile(path) as archive:
                part = archive.getinfo('word/document.xml')
                if part.file_size > 20 * MAX_BYTES:
                    raise ValueError('The file is too large to read.')
                document = archive.read(part)
            if b'<!DOCTYPE' in document or b'<!ENTITY' in document:
                raise ValueError('That Word file cannot be read safely.')
            tree = ElementTree.fromstring(document)
        except (BadZipFile, KeyError, ElementTree.ParseError):
            raise ValueError('That Word file could not be read.') from None
        space = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        return '\n'.join(''.join(run.text or '' for run in paragraph.iter(space + 't')) for paragraph in tree.iter(space + 'p'))
    data = path.read_bytes()
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16')
    if b'\0' in data[:4096]:
        raise ValueError(f'Figgy cannot read {path.suffix or "this kind of"} files yet, only text and Word files.')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        return data.decode('cp1252', errors='replace')


def write(path, text, *, new=False):
    """Write a text file in one step, so a crash cannot leave half of it."""
    if new:
        with path.open('x', encoding='utf-8') as file:
            file.write(text)
        return
    partial = path.with_name(path.name + '.figgy-part')
    try:
        partial.write_text(text, encoding='utf-8')
        os.replace(partial, path)
    finally:
        partial.unlink(missing_ok=True)


class _Operation(ctypes.Structure):
    _fields_ = [('hwnd', ctypes.c_void_p), ('func', ctypes.c_uint), ('source', ctypes.c_wchar_p), ('target', ctypes.c_wchar_p),
                ('flags', ctypes.c_ushort), ('aborted', ctypes.c_int), ('names', ctypes.c_void_p), ('title', ctypes.c_wchar_p)]


def recycle(path):
    """Move a file to the Recycle Bin, or to the Trash on a Mac. Windows asks first if it is too large for the bin."""
    if MAC:
        try:
            done = mac.script(mac.TRASH, str(path)).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            done = False
        if not done or os.path.lexists(path):
            raise ValueError('macOS did not move the file to the Trash.')
        return
    if not WINDOWS:
        raise ValueError('Deleting files works only on Windows and on a Mac.')
    delete, undo, no_question, quiet, no_errors, warn = 3, 0x40, 0x10, 0x4, 0x400, 0x4000
    operation = _Operation(None, delete, str(path) + '\0', None, undo | no_question | quiet | no_errors | warn, 0, None, None)
    if ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation)) or operation.aborted or path.exists():
        raise ValueError('Windows did not move the file to the Recycle Bin.')
