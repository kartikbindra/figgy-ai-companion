"""Text streaming from the local Codex app server using its ChatGPT sign-in."""
from contextlib import contextmanager
from collections import deque
from itertools import count
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import tomllib


MODEL = 'gpt-6-luna'


def mcp_overrides():
    config_path = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'config.toml'
    if not config_path.is_file():
        return []
    with config_path.open('rb') as config_file:
        servers = tomllib.load(config_file).get('mcp_servers', {})
    return [argument for name in servers for argument in (
        '-c', f'mcp_servers.{json.dumps(name)}={{enabled=false,command="figgy-disabled-mcp"}}',
    )]


class CodexCompanion:
    """Own one subprocess and ephemeral Codex thread per Figgy turn."""

    def status(self):
        return {'companion_input_budget': 12000, 'input_budget_unit': 'UTF-8 bytes'}

    def count_tokens(self, messages):
        return sum(len(message.content.encode('utf-8')) + 32 for message in messages)

    @contextmanager
    def connect(self, *, cancel=None, executable=None):
        executable = executable or shutil.which('codex')
        if not executable:
            raise RuntimeError('Codex CLI is missing from PATH. Install Codex and run codex login.')
        env = os.environ.copy()
        for key in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'FIGGY_JOURNAL_TOKEN', 'FIGGY_JOURNAL_URL',
                    'FIGGY_JOURNAL_SERVER'):
            env.pop(key, None)
        command = [executable, 'app-server', '-c', 'model_provider="openai"', '-c', 'web_search="disabled"']
        for feature in ('shell_tool', 'plugins', 'apps', 'hooks', 'memories', 'multi_agent', 'multi_agent_v2'):
            command.extend(('--disable', feature))
        command.extend(mcp_overrides())
        with TemporaryDirectory(prefix='figgy-codex-') as workspace:
            with subprocess.Popen(command, cwd=workspace, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1,
                                  creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
                                  start_new_session=os.name != 'nt') as process:
                try:
                    yield CodexConnection(process, workspace, cancel=cancel)
                finally:
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()


class CodexConnection:
    def __init__(self, process, workspace, *, cancel=None):
        self.process = process
        self.workspace = workspace
        self.cancel = cancel
        self.events = Queue()
        self.ids = count(1)
        self.deadline = time.monotonic() + 120
        threading.Thread(target=self.read_events, daemon=True).start()
        self.request('initialize', {'clientInfo': {'name': 'figgy_cli', 'title': 'Figgy CLI', 'version': '0.1.0'}})
        self.send({'method': 'initialized'})
        account = self.request('account/read', {}).get('account') or {}
        if account.get('type') != 'chatgpt':
            raise RuntimeError('Figgy needs a ChatGPT sign-in. Run codex login and choose Sign in with ChatGPT.')

    def read_events(self):
        try:
            for line in self.process.stdout:
                self.events.put(json.loads(line))
        except (OSError, ValueError) as exc:
            self.events.put(exc)
        finally:
            self.events.put(None)

    def receive(self):
        while (remaining := self.deadline - time.monotonic()) > 0:
            if self.cancel is not None and self.cancel.is_set():
                raise InterruptedError('Figgy stopped the reply.')
            try:
                message = self.events.get(timeout=min(.15, remaining))
                break
            except Empty:
                continue
        else:
            raise RuntimeError('Codex did not finish within 120 seconds.')
        if message is None or isinstance(message, Exception):
            raise RuntimeError('Codex closed its local connection. Check codex --version and codex login status.')
        if 'id' in message and 'method' in message:
            self.send({'id': message['id'], 'error': {'code': -32601, 'message': 'Figgy only accepts text replies.'}})
        return message

    def send(self, value):
        try:
            self.process.stdin.write(json.dumps(value, ensure_ascii=True) + '\n')
            self.process.stdin.flush()
        except OSError as exc:
            raise RuntimeError('Could not write to Codex. Check codex login status.') from exc

    def request(self, method, params, notifications=None):
        identifier = next(self.ids)
        self.send({'method': method, 'id': identifier, 'params': params})
        while True:
            message = self.receive()
            if message.get('id') == identifier and 'method' not in message:
                if 'error' in message:
                    raise RuntimeError(message['error'].get('message', 'Codex rejected the request.'))
                return message['result']
            if notifications is not None and 'id' not in message:
                notifications.append(message)

    def generate(self, messages, on_text, *, image=None):
        system, *history, current = messages
        thread = self.request('thread/start', {
            'model': MODEL, 'modelProvider': 'openai', 'cwd': self.workspace, 'ephemeral': True,
            'sandbox': 'read-only', 'approvalPolicy': 'never', 'baseInstructions': system.content,
            'config': {'model_reasoning_effort': 'none'},
        })
        if thread['model'] != MODEL:
            raise RuntimeError(f'Codex selected {thread["model"]}, but Figgy requested {MODEL}.')
        thread_id = thread['thread']['id']
        if history:
            self.request('thread/inject_items', {'threadId': thread_id, 'items': [
                {'type': 'message', 'role': message.role, 'content': [
                    {'type': 'input_text' if message.role == 'user' else 'output_text', 'text': message.content},
                ]} for message in history
            ]})
        started = time.monotonic()
        notifications = deque()
        inputs = [{'type': 'text', 'text': current.content, 'text_elements': []}]
        if image is not None:
            inputs.append({'type': 'image', 'url': image})
        self.request('turn/start', {'threadId': thread_id, 'input': inputs}, notifications)
        reply = ''
        spoken_items = {}
        metrics = {}
        while True:
            message = notifications.popleft() if notifications else self.receive()
            params = message.get('params', {})
            if params.get('threadId') != thread_id:
                continue
            method = message.get('method')
            if method == 'item/started':
                item = params['item']
                if item['type'] == 'agentMessage':
                    spoken_items[item['id']] = item.get('phase') != 'commentary'
            elif method == 'item/agentMessage/delta' and spoken_items.get(params['itemId'], True):
                delta = params['delta']
                metrics.setdefault('first_token_seconds', round(time.monotonic() - started, 3))
                reply += delta
                on_text(delta)
            elif method == 'item/completed':
                item = params['item']
                if item['type'] == 'agentMessage' and item.get('phase') != 'commentary' and not reply:
                    reply = item['text']
                    on_text(reply)
            elif method == 'thread/tokenUsage/updated':
                usage = params['tokenUsage']['total']
                metrics.update(tokens=usage['outputTokens'], prompt_tokens=usage['inputTokens'])
            elif method == 'turn/completed':
                turn = params['turn']
                if turn['status'] != 'completed':
                    raise RuntimeError((turn.get('error') or {}).get('message', f'Codex turn {turn["status"]}.'))
                if not reply.strip():
                    raise RuntimeError('Luna returned an empty reply.')
                metrics['seconds'] = round(time.monotonic() - started, 3)
                return reply.strip(), metrics
