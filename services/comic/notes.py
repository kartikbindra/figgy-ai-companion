"""Check Figgy's reference notes in the browser. Every choice is saved straight to references.txt.

    python -m services.comic.notes
"""
import argparse
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import threading
import webbrowser

from services.comic import HOME, references
from services.comic.review import Handler as LocalPage

PAGE = Path(__file__).with_name('notes.html')
KEPT = HOME / 'references-checked.json'
SECTION, REMOVED = '# --- ', '#removed '  # Figgy skips every line that starts with #.
LONGEST = 120


class Refused(ValueError):
    """The change cannot be saved. The message is shown on the page."""


def parse(line):
    """Return (cues, name, fact, removed) for a note, or None for any other line."""
    removed = line.startswith(REMOVED)
    parts = line.removeprefix(REMOVED).split(' | ')
    if len(parts) != 3 or (line.startswith('#') and not removed):
        return None
    return (*(part.strip() for part in parts), removed)


def uid(name, fact):
    return references.note([], name, fact)['id']


def checked(cues, name, fact):
    """Tidy an edited note, or say what is wrong with it."""
    if not all(isinstance(value, str) for value in (cues, name, fact)):
        raise Refused('Bad request')
    cues, name, fact = (' '.join(value.split()) for value in (cues, name, fact))
    cues = ', '.join(cue.strip() for cue in cues.split(',') if cue.strip(' ~*'))
    if '|' in cues + name + fact:
        raise Refused('Leave out the | character. The file uses it to separate the parts.')
    if not cues or not name or not fact:
        raise Refused('Fill in all three boxes.')
    if cues.startswith('#'):
        raise Refused('The words that bring it up cannot start with #.')
    if len(fact) > LONGEST:
        raise Refused(f'Keep the fact under {LONGEST} characters. It is {len(fact)} now.')
    return cues, name, fact


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + '.tmp')
    partial.write_text(text, encoding='utf-8', newline='')
    partial.replace(path)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # On Windows, reuse would let two copies share the port.
    daemon_threads = True

    def __init__(self, port, path=None, kept=None):
        self.path, self.kept_path, self.lock = path or references.NOTES, kept or KEPT, threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)

    def lines(self):
        with open(self.path, encoding='utf-8', newline='') as file:  # Leaves the line endings alone.
            return file.read().splitlines(keepends=True)

    def kept(self):
        try:
            return set(json.loads(self.kept_path.read_text(encoding='utf-8')))
        except FileNotFoundError:
            return set()
        except (ValueError, TypeError):
            raise Refused(f'{self.kept_path} is damaged. Delete it to start the checking again.') from None

    def rows(self):
        with self.lock:
            found, section, kept = [], 'Other', self.kept()
            for line in self.lines():
                if line.startswith(SECTION):
                    section = line.removeprefix(SECTION).strip()
                elif item := parse(line):
                    cues, name, fact, removed = item
                    note = uid(name, fact)
                    found.append({'id': note, 'section': section, 'cues': cues, 'name': name, 'fact': fact,
                                  'state': 'removed' if removed else 'kept' if note in kept else 'new'})
            return found

    def keep(self, ids, wanted):
        with self.lock:
            notes = {uid(*item[1:3]) for line in self.lines() if (item := parse(line)) and not item[3]}
            if not set(ids) <= notes:
                raise KeyError
            kept = self.kept()
            self.save_kept(kept | set(ids) if wanted else kept - set(ids))

    def save_kept(self, ids):
        write(self.kept_path, json.dumps(sorted(ids)))

    def change(self, note, action, new=None):
        # Read again each time: the file may have been edited by hand since the page opened.
        with self.lock:
            lines = self.lines()
            items = {uid(*item[1:3]): (index, item) for index, line in enumerate(lines) if (item := parse(line))}
            index, (cues, name, fact, removed) = items[note]
            if action == 'edit':
                cues, name, fact = new
                if removed:
                    raise Refused('Put the note back before you change it.')
                if uid(name, fact) != note and uid(name, fact) in items:
                    raise Refused('There is already a note with that name and fact.')
            else:
                removed = action == 'remove'
            end = lines[index][len(lines[index].rstrip('\r\n')):]
            lines[index] = REMOVED * removed + ' | '.join((cues, name, fact)) + end
            # An edited note counts as checked, and a removed one has to be checked again. If the second save fails, this one does no harm.
            self.save_kept(self.kept() | {uid(name, fact)} if action == 'edit' else self.kept() - {note})
            write(self.path, ''.join(lines))
            return {'id': uid(name, fact), 'cues': cues, 'name': name, 'fact': fact}


class Handler(LocalPage):
    def do_GET(self):
        if not self.local():
            return self.reply(403, {'error': 'Open this page from its own address.'})
        if self.path == '/':
            return self.reply(200, PAGE.read_bytes(), 'text/html')
        if self.path != '/rows':
            return self.reply(404, {'error': 'Not found'})
        try:
            self.reply(200, self.server.rows())
        except Refused as error:
            self.reply(409, {'error': str(error)})
        except OSError as error:
            self.reply(500, {'error': f'The notes could not be read: {error.strerror}.'})

    def do_POST(self):
        size = int(self.headers.get('Content-Length') or 0)
        if not self.local() or self.headers.get('Content-Type') != 'application/json' or size > 8192:
            return self.reply(403, {'error': 'Open this page from its own address.'})
        try:
            body = json.loads(self.rfile.read(size))
            action, new = body['action'], None
            if self.path != '/change' or action not in ('keep', 'unkeep', 'remove', 'restore', 'edit'):
                raise ValueError
            target = [str(note) for note in body['ids']] if action in ('keep', 'unkeep') else str(body['id'])
            if action == 'edit':
                new = checked(body['cues'], body['name'], body['fact'])
        except Refused as error:
            return self.reply(400, {'error': str(error)})
        except (ValueError, KeyError, TypeError):
            return self.reply(400, {'error': 'Bad request'})
        try:
            if isinstance(target, list):
                self.server.keep(target, action == 'keep')
                self.reply(200, {'saved': True})
            else:
                self.reply(200, self.server.change(target, action, new))
        except Refused as error:
            self.reply(400, {'error': str(error)})
        except KeyError:
            self.reply(404, {'error': 'That note is no longer in the file. Reload the page.'})
        except OSError as error:
            self.reply(500, {'error': f'Not saved: {error.strerror}. Close references.txt if it is open in another program, then try again.'})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8798)
    parser.add_argument('--file', type=Path, help='Check a different file')
    parser.add_argument('--no-open', action='store_true', help='Do not open a browser')
    args = parser.parse_args()
    try:
        # A different file gets its own list of checked notes.
        server = Server(args.port, args.file, args.file and args.file.with_suffix('.checked.json'))
    except OSError:
        raise SystemExit(f'Port {args.port} is busy. The page may already be open. Otherwise add --port {args.port + 1}.')
    address = f'http://127.0.0.1:{server.server_port}/'
    print(f'Checking notes at {address}. Press Ctrl+C to stop.', flush=True)
    if not args.no_open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
