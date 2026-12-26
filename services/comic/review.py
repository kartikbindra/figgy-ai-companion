"""Judge mined comebacks one at a time in the browser. Every choice is saved straight to comebacks.tsv.

    python -m services.comic.review
"""
import argparse
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import comebacks
from .data import key

PAGE = Path(__file__).with_name('review.html')
DECISIONS = {'keep', 'drop', 'pending'}


def shown(text):
    """Undo the spreadsheet guard that comebacks.safe adds."""
    return text[1:] if text[:1] == "'" and text[1:2] in set('=+-@') else text


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # On Windows, reuse would let two copies share the port.
    daemon_threads = True

    def __init__(self, port, path=None):
        self.path, self.lock = path or comebacks.REVIEW, threading.Lock()
        super().__init__(('127.0.0.1', port), Handler)

    def rows(self):
        with self.lock:
            return [dict(id=key(r['reply']), decision=r['decision'], mode=r['mode'], culture=bool(r['culture']),
                         score=int(r['score']), subreddit=r['subreddit'], he_says=shown(r['he_says']),
                         reply=shown(r['reply'])) for r in comebacks.read_review(self.path)]

    def decide(self, uid, decision):
        # Read again each time: the filter may have been rerun, or the file edited, since the page opened.
        with self.lock:
            rows = comebacks.read_review(self.path)
            row = next((r for r in rows if key(r['reply']) == uid), None)
            if row is None:
                raise KeyError(uid)
            row['decision'] = decision
            comebacks.save_review(rows, self.path)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, kind='application/json'):
        body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Other websites open in the same browser must not be able to read or change the list."""
        hosts = {f'{name}:{self.server.server_port}' for name in ('127.0.0.1', 'localhost')}
        origin = self.headers.get('Origin')
        return self.headers.get('Host') in hosts and (not origin or origin.removeprefix('http://') in hosts)

    def refuse(self, size):
        # Windows can drop the connection, and the answer with it, when part of a request is left unread.
        self.rfile.read(max(0, min(size, 65536)))
        self.reply(403, {'error': 'Open this page from its own address.'})

    def do_GET(self):
        if not self.local():
            return self.reply(403, {'error': 'Open this page from its own address.'})
        if self.path == '/':
            return self.reply(200, PAGE.read_bytes(), 'text/html')
        if self.path == '/rows':
            try:
                return self.reply(200, self.server.rows())
            except FileNotFoundError:
                return self.reply(404, {'error': 'There is no review list yet. Run python -m services.comic.comebacks --fetch'})
        self.reply(404, {'error': 'Not found'})

    def do_POST(self):
        size = int(self.headers.get('Content-Length') or 0)
        if not self.local() or self.headers.get('Content-Type') != 'application/json' or size > 4096:
            return self.refuse(size)
        try:
            body = json.loads(self.rfile.read(size))
            uid, decision = body['id'], body['decision']
        except (ValueError, KeyError, TypeError):
            return self.reply(400, {'error': 'Bad request'})
        if self.path != '/decide' or decision not in DECISIONS:
            return self.reply(400, {'error': 'Bad request'})
        try:
            self.server.decide(uid, decision)
        except KeyError:
            return self.reply(404, {'error': 'That comeback is no longer in the list. Reload the page.'})
        except OSError as error:
            return self.reply(500, {'error': f'Not saved: {error.strerror}. Close the file if it is open in another '
                                             'program, and check that the drive has free space.'})
        self.reply(200, {'saved': True})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8797)
    parser.add_argument('--file', type=Path, help='Review a different list')
    parser.add_argument('--no-open', action='store_true', help='Do not open a browser')
    args = parser.parse_args()
    try:
        server = Server(args.port, args.file)
    except OSError:
        raise SystemExit(f'Port {args.port} is busy. The page may already be open. Otherwise add --port {args.port + 1}.')
    address = f'http://127.0.0.1:{server.server_port}/'
    print(f'Judging comebacks at {address}. Press Ctrl+C to stop.', flush=True)
    if not args.no_open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
