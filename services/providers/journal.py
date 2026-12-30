"""Figgy's client for the private journal and Mindset Vault endpoint. Without one, services/storage/journal.py takes its place."""
from datetime import date
from http.client import HTTPException
from itertools import count
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from services.home import FIGGY_DIR, ROOT
from services.inference.work import JobError


LOGGER = logging.getLogger(__name__)
TOOLS = {'progress': 'add_entry', 'thought': 'add_thought'}
LOOPBACK = {'localhost', '127.0.0.1', '::1'}
PROTOCOL = '2025-11-25'
MAX_RESPONSE = 2 * 1024 * 1024
START_SECONDS = 20
UNAVAILABLE = 'The journal is unavailable right now.'  # scripts/journal_server.mjs says this.
# All that the journal's server may see of Figgy's environment.
SERVER_ENV = ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'HOME', 'USERPROFILE', 'HTTPS_PROXY', 'NODE_EXTRA_CA_CERTS',
              'FIGGY_JOURNAL_URL', 'FIGGY_JOURNAL_TOKEN', 'FIGGY_JOURNAL_FOLDER')


def connected():
    """Whether .env names a journal of its own. With only half of the settings it still counts, so that no entry lands in the wrong place."""
    return any(os.environ.get('FIGGY_JOURNAL_' + key) for key in ('URL', 'TOKEN', 'SERVER', 'FOLDER'))


class LocalServer:
    """The journal's tools, served from its own folder on this computer. It is a small Node program, so it needs no video memory."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.closed = False

    def start(self):
        """Start it unless it runs already, and wait until it answers. Without a journal folder there is nothing to start."""
        folder = os.environ.get('FIGGY_JOURNAL_FOLDER')
        if not folder:
            return
        with self.lock:
            if self.closed:
                raise JobError(503, 'Figgy is closing.')
            if self.process and self.process.poll() is None:
                return
            node = shutil.which('node')
            if not node:
                raise JobError(503, 'Install Node.js to use the journal on this computer.')
            if not (Path(folder) / 'node_modules').is_dir():
                raise JobError(503, 'The journal folder is missing, or it needs npm ci. Check FIGGY_JOURNAL_FOLDER in .env.')
            FIGGY_DIR.mkdir(exist_ok=True)
            with (FIGGY_DIR / 'journal.log').open('ab') as log:
                process = subprocess.Popen(
                    [node, '--conditions=react-server', str(ROOT / 'scripts' / 'journal_server.mjs')], cwd=folder,
                    env={key: value for key, value in os.environ.items() if key.upper() in SERVER_ENV},
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            late = threading.Timer(START_SECONDS, process.kill)
            late.start()
            answer = process.stdout.readline().strip()
            late.cancel()
            if answer != 'READY':
                process.kill()
                raise JobError(503, 'Another program uses the port of the journal. Change FIGGY_JOURNAL_URL in .env.' if 'EADDRINUSE' in answer
                               else 'The journal on this computer did not start. The reason is in .figgy/journal.log.')
            self.process = process

    def begin(self):
        """Start it with Figgy, so that the first question does not wait."""
        try:
            self.start()
        except (JobError, OSError) as error:
            LOGGER.warning('Figgy could not start the journal: %s', error)

    def close(self):
        with self.lock:
            self.closed = True
            if self.process and self.process.poll() is None:
                self.process.stdin.close()  # It ends itself when this pipe closes.
                try:
                    self.process.wait(3)
                except subprocess.TimeoutExpired:
                    self.process.kill()


local = LocalServer()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class JournalClient:
    def __init__(self):
        url, token, self.expected_server = (os.environ.get('FIGGY_JOURNAL_' + key) for key in ('URL', 'TOKEN', 'SERVER'))
        if not url or not token:
            raise JobError(503, 'Set up the journal in the .env file to connect Figgy.')
        if not isinstance(token, str) or len(token) < 32 or any(not 33 <= ord(char) <= 126 for char in token):
            raise JobError(503, 'Check the journal write token.')
        try:
            if not isinstance(url, str) or any(ord(char) <= 32 for char in url):
                raise ValueError()
            parsed = urlsplit(url)
            local = parsed.hostname in LOOPBACK
            if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment or parsed.port == 0
                    or parsed.path != '/mcp' or not (parsed.scheme == 'https' or local and parsed.scheme == 'http')):
                raise ValueError()
        except ValueError:
            raise JobError(503, 'Use an HTTPS /mcp URL or a local HTTP /mcp URL for the journal.') from None
        self.url = url
        self.opener = build_opener(NoRedirect(), *([ProxyHandler({})] if local else []))
        self.headers = {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
                        'Accept': 'application/json, text/event-stream'}
        self.ids = count(1)

    def send(self, method, params, *, notification=False):
        payload = {'jsonrpc': '2.0', 'method': method, 'params': params}
        if not notification:
            payload['id'] = next(self.ids)
        failure = ('The journal connection did not confirm the save. Check the destination before retrying.'
                   if method == 'tools/call' else 'Figgy could not connect to the journal.')
        try:
            request = Request(self.url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
                              headers=self.headers, method='POST')
            with self.opener.open(request, timeout=10) as response:
                if notification and response.status == 202:
                    return None
                raw = response.read(MAX_RESPONSE + 1)
                if notification or len(raw) > MAX_RESPONSE or response.headers.get_content_type() != 'application/json':
                    raise ValueError()
                result = json.loads(raw)
                if (not isinstance(result, dict) or result.get('jsonrpc') != '2.0'
                        or result.get('id') != payload['id']):
                    raise ValueError()
                output = result.get('result')
                if isinstance(output, dict):
                    return output
                error = result.get('error')
                if method == 'tools/call' and isinstance(error, dict) and error.get('code') in (-32601, -32602):
                    raise JobError(403, 'The save was rejected. Check that the journal token has write access.')
        except HTTPError as error:
            error.close()
            if error.code in (401, 403):
                raise JobError(503, 'The journal connection rejected the token. Check the token and its access.') from None
            if error.code == 404:
                raise JobError(503, 'The journal endpoint is disabled or the URL is incorrect.') from None
        except (OSError, ValueError, HTTPException):
            pass
        raise JobError(502, failure)

    def connect(self):
        if urlsplit(self.url).hostname in LOOPBACK:
            local.start()
        info = self.send('initialize', {
            'protocolVersion': PROTOCOL, 'capabilities': {},
            'clientInfo': {'name': 'figgy-desktop', 'version': '0.1.0'},
        })
        server = info.get('serverInfo')
        name = server.get('name') if isinstance(server, dict) else None
        if (not isinstance(name, str) or not name or info.get('protocolVersion') != PROTOCOL
                or (self.expected_server and name != self.expected_server)):
            raise JobError(502, 'The endpoint did not identify itself as a compatible journal service.')
        self.headers['MCP-Protocol-Version'] = PROTOCOL
        self.send('notifications/initialized', {}, notification=True)


def call(name, /, **arguments):
    """Use one of the journal's tools and return its answer."""
    client = JournalClient()
    client.connect()
    result = client.send('tools/call', {'name': name, 'arguments': arguments})
    if result.get('isError'):
        words = ' '.join(part.get('text', '') for part in result.get('content') or [] if isinstance(part, dict))
        # The journal says this when its database failed, so a save may have gone through or not.
        raise JobError(502 if words == UNAVAILABLE else 400, words[:300] or 'The journal refused that.')
    data = result.get('structuredContent')
    if not isinstance(data, dict):
        raise JobError(502, 'The journal gave an unreadable answer.')
    return data


def check_connection():
    client = JournalClient()
    client.connect()
    result = client.send('tools/list', {})
    tools = result.get('tools')
    if not isinstance(tools, list):
        raise JobError(502, 'The journal connection returned an unreadable tool list.')
    names = {tool['name'] for tool in tools if isinstance(tool, dict) and isinstance(tool.get('name'), str)}
    return {'canWrite': names.issuperset(TOOLS.values())}


def save(kind, content):
    if not isinstance(kind, str) or kind not in TOOLS:
        raise ValueError('Choose progress or thought.')
    if not isinstance(content, str) or not 0 < len(content.strip()) <= 10_000:
        raise ValueError('Enter a note between 1 and 10,000 characters.')
    arguments = {'content': content.strip()}
    if kind == 'progress':
        arguments['date'] = date.today().isoformat()
    client = JournalClient()
    client.connect()
    result = client.send('tools/call', {'name': TOOLS[kind], 'arguments': arguments})
    destination = 'journal' if kind == 'progress' else 'Mindset Vault'
    if result.get('isError'):
        raise JobError(502, f'Could not save to your {destination}. Check the connection and the entry before retrying.')
    receipt = result.get('structuredContent')
    try:
        if not isinstance(receipt, dict) or not isinstance(receipt.get('id'), str):
            raise ValueError()
        identifier = str(UUID(receipt['id']))
        if kind == 'progress' and receipt.get('date') == arguments['date']:
            return {'id': identifier, 'date': receipt['date']}
        if kind == 'thought' and type(receipt.get('year')) is int and 1 <= receipt['year'] <= 9999:
            return {'id': identifier, 'year': receipt['year']}
    except ValueError:
        pass
    raise JobError(502, f'The save was not confirmed. Check your {destination} before retrying.')
