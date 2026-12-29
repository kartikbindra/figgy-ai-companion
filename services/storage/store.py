"""Short SQLite transactions. No connection/transaction spans model execution."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import threading
import uuid

from services.inference.jobs import JobError
from services.personality.compose import Personality
from services.personality.crisis import CRISIS_REPLY, STILL_UNSAFE, is_crisis
from .memory import asked_facts, compact, extract, recall_intent, search_terms


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.checkpoints = {}
        with self.connect() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 3:
                raise ValueError('This database was created by a newer application version.')
            db.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, settings TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS turns (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    request_key TEXT UNIQUE NOT NULL, input_hash TEXT NOT NULL, message TEXT NOT NULL,
                    status TEXT NOT NULL, snapshot TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
                CREATE UNIQUE INDEX IF NOT EXISTS one_pending_turn ON turns(conversation_id) WHERE status='pending';
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY, profile TEXT NOT NULL DEFAULT 'local', key TEXT NOT NULL,
                    content TEXT NOT NULL, source_turn TEXT REFERENCES turns(id) ON DELETE CASCADE,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(profile,key));
            ''')
            if version < 2:
                # One-time upgrade of the studio-sized companion presets. Preserve
                # turn records and all other preferences, including the user's text.
                for row in db.execute('SELECT id,settings FROM conversations').fetchall():
                    settings = json.loads(row['settings'])
                    if settings.get('max_tokens', 128) <= 256:
                        settings['max_tokens'] = 2048
                        db.execute('UPDATE conversations SET settings=? WHERE id=?', (json.dumps(settings), row['id']))
                db.execute('PRAGMA user_version=2')
            if version < 3:
                columns = {row[1] for row in db.execute('PRAGMA table_info(memories)')}
                for name, definition in (('kind', "TEXT NOT NULL DEFAULT 'fact'"), ('last_used_at', 'TEXT'), ('use_count', 'INTEGER NOT NULL DEFAULT 0')):
                    if name not in columns:
                        db.execute(f'ALTER TABLE memories ADD COLUMN {name} {definition}')
                db.execute('''CREATE TABLE IF NOT EXISTS memory_processed_turns (
                    turn_id TEXT PRIMARY KEY REFERENCES turns(id) ON DELETE CASCADE,
                    memory_enabled INTEGER NOT NULL, learned_count INTEGER NOT NULL)''')
                db.execute('PRAGMA user_version=3')
            # Search all memories, not just the latest 100 shown in the UI.
            try:
                db.executescript('''
                    CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content, content='memories', content_rowid='id', tokenize='porter unicode61');
                    CREATE TRIGGER IF NOT EXISTS memory_insert AFTER INSERT ON memories BEGIN
                        INSERT INTO memories_fts(rowid,content) VALUES(new.id,new.content); END;
                    CREATE TRIGGER IF NOT EXISTS memory_delete AFTER DELETE ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts,rowid,content) VALUES('delete',old.id,old.content); END;
                    CREATE TRIGGER IF NOT EXISTS memory_update AFTER UPDATE OF content ON memories BEGIN
                        INSERT INTO memories_fts(memories_fts,rowid,content) VALUES('delete',old.id,old.content);
                        INSERT INTO memories_fts(rowid,content) VALUES(new.id,new.content); END;
                ''')
                if version < 3:
                    db.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
                self.memory_fts = True
            except sqlite3.OperationalError:
                self.memory_fts = False
            rows = db.execute("SELECT id,snapshot FROM turns WHERE status='pending'").fetchall()
            for row in rows:
                snapshot = json.loads(row['snapshot'])
                snapshot.update(status='interrupted', error='Service restarted before this turn finished.')
                db.execute("UPDATE turns SET status='interrupted',snapshot=? WHERE id=?", (json.dumps(snapshot), row['id']))
            # Idempotent backfill honors the setting frozen on each historical turn.
            # The ledger also prevents deleted memories reappearing after restart.
            for row in db.execute('''SELECT * FROM turns WHERE status='complete' AND id NOT IN
                    (SELECT turn_id FROM memory_processed_turns) ORDER BY rowid''').fetchall():
                snapshot = json.loads(row['snapshot'])
                snapshot['memory_update'] = self._learn(db, row, snapshot)
                db.execute('UPDATE turns SET snapshot=? WHERE id=?', (json.dumps(snapshot), row['id']))

    @contextmanager
    def connect(self):
        with self.lock:
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            try:
                with db:
                    yield db
            finally:
                db.close()

    def create(self, title='New conversation'):
        if not isinstance(title, str) or not title.strip() or len(title) > 100:
            raise ValueError('Conversation title must contain 1–100 characters.')
        identifier = uuid.uuid4().hex
        with self.connect() as db:
            db.execute('INSERT INTO conversations(id,title,settings) VALUES (?,?,?)',
                       (identifier, title.strip(), json.dumps(Personality().document())))
        return self.conversation(identifier)

    def conversations(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('SELECT id,title,created_at FROM conversations ORDER BY rowid DESC LIMIT 100')]

    def conversation(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT * FROM conversations WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise JobError(404, 'Conversation not found.')
            result = dict(row)
            # Older conversations receive new defaults without a database migration.
            result['settings'] = Personality.parse(json.loads(result['settings'])).document()
            result['turns'] = [json.loads(t['snapshot']) for t in db.execute(
                'SELECT snapshot FROM (SELECT rowid,snapshot FROM turns WHERE conversation_id=? ORDER BY rowid DESC LIMIT 100) ORDER BY rowid',
                (identifier,))]
            return result

    def settings(self, identifier, value):
        settings = Personality.parse(value).document()
        with self.connect() as db:
            if not db.execute('UPDATE conversations SET settings=? WHERE id=?', (json.dumps(settings), identifier)).rowcount:
                raise JobError(404, 'Conversation not found.')
        return settings

    def previous(self, key, input_hash):
        with self.connect() as db:
            row = db.execute('SELECT * FROM turns WHERE request_key=?', (key,)).fetchone()
            if row:
                if row['input_hash'] != input_hash:
                    raise JobError(409, 'This submission key belongs to a different turn.')
                return json.loads(row['snapshot'])

    def ensure_available(self, identifier):
        with self.connect() as db:
            if db.execute("SELECT 1 FROM turns WHERE conversation_id=? AND status='pending'", (identifier,)).fetchone():
                raise JobError(409, 'Wait for this conversation’s active turn to finish, or stop it.')

    def bind(self, snapshot, key, input_hash):
        with self.connect() as db:
            self._bind(db, snapshot, key, input_hash)

    def _bind(self, db, snapshot, key, input_hash):
        request = snapshot['request']
        db.execute('INSERT INTO turns(id,conversation_id,request_key,input_hash,message,status,snapshot) VALUES (?,?,?,?,?,?,?)',
                   (snapshot['id'], request['conversation_id'], key, input_hash, request['prompt'], 'pending', json.dumps(snapshot)))

    def finish(self, snapshot):
        if snapshot['request'].get('kind') != 'chat':
            return
        with self.connect() as db:
            return self._finish(db, snapshot)

    def add_metrics(self, identifier, values):
        """Merge later measurements into a finished turn. Return its metrics, or None if there is no such turn."""
        with self.connect() as db:
            row = db.execute("SELECT snapshot FROM turns WHERE id=? AND status!='pending'", (identifier,)).fetchone()
            if not row:
                return None
            snapshot = json.loads(row['snapshot'])
            snapshot['metrics'] = {**(snapshot.get('metrics') or {}), **values}
            db.execute('UPDATE turns SET snapshot=? WHERE id=?', (json.dumps(snapshot), identifier))
            return snapshot['metrics']

    def record_chat(self, snapshot):
        """Record a finished chat and any learned memories in one transaction."""
        with self.connect() as db:
            self._bind(db, snapshot, snapshot['id'], snapshot['id'])
            return self._finish(db, snapshot)

    def _finish(self, db, snapshot):
        row = db.execute('SELECT * FROM turns WHERE id=?', (snapshot['id'],)).fetchone()
        if not row or row['status'] != 'pending':
            return
        self.checkpoints.pop(snapshot['id'], None)
        update = self._learn(db, row, snapshot) if snapshot['status'] == 'complete' else None
        snapshot['memory_update'] = update
        db.execute('UPDATE turns SET status=?,snapshot=? WHERE id=?', (snapshot['status'], json.dumps(snapshot), snapshot['id']))
        return update

    def _learn(self, db, row, snapshot):
        config = json.loads(snapshot['request']['provenance'])['settings']
        enabled = config.get('memory', True)
        if not db.execute('INSERT OR IGNORE INTO memory_processed_turns VALUES (?,?,0)', (row['id'], int(enabled))).rowcount:
            return snapshot.get('memory_update')
        learned = []
        if enabled:
            reply = snapshot['outputs'].get('reply', '')
            if config.get('persona') == 'dark_comedian' and not config.get('fusion') and reply not in (CRISIS_REPLY, STILL_UNSAFE):
                reply = ''  # He repeats his own old jokes when he sees them again.
            for item in extract(row['message'], reply, row['id'], row['created_at'], episode=not snapshot.get('tool') and 'steps' not in snapshot):
                result = db.execute('''INSERT INTO memories(key,content,kind,source_turn) VALUES (?,?,?,?)
                    ON CONFLICT(profile,key) DO UPDATE SET content=excluded.content,kind=excluded.kind,
                    source_turn=excluded.source_turn,updated_at=CURRENT_TIMESTAMP RETURNING id''',
                    (item['key'], item['content'], item['kind'], row['id'])).fetchone()
                learned.append(result[0])
            context = json.loads(snapshot['request']['provenance']).get('context') or {}
            for memory_id in context.get('memory_ids', []):
                db.execute('UPDATE memories SET use_count=use_count+1,last_used_at=CURRENT_TIMESTAMP WHERE id=?', (memory_id,))
        db.execute('UPDATE memory_processed_turns SET learned_count=? WHERE turn_id=?', (len(learned), row['id']))
        return {'enabled': bool(enabled), 'learned_ids': learned, 'learned_count': len(learned)}

    def checkpoint(self, snapshot):
        import time
        if snapshot['request'].get('kind') != 'chat':
            return
        now = time.monotonic()
        with self.lock:
            if now - self.checkpoints.get(snapshot['id'], 0) < 1:
                return
            with self.connect() as db:
                db.execute("UPDATE turns SET snapshot=? WHERE id=? AND status='pending'", (json.dumps(snapshot), snapshot['id']))
            self.checkpoints[snapshot['id']] = now

    def memories(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT m.*,t.conversation_id,t.created_at AS source_at,c.title AS source_title
                FROM memories m LEFT JOIN turns t ON t.id=m.source_turn LEFT JOIN conversations c ON c.id=t.conversation_id
                WHERE m.profile='local' ORDER BY m.updated_at DESC,m.id DESC LIMIT 200''')]

    def memory_status(self):
        with self.connect() as db:
            counts = dict(db.execute("SELECT kind,count(*) FROM memories WHERE profile='local' GROUP BY kind").fetchall())
            processed = db.execute('SELECT count(*),coalesce(sum(memory_enabled),0) FROM memory_processed_turns').fetchone()
            return {'counts': counts, 'processed_turns': processed[0], 'memory_enabled_turns': processed[1],
                    'search': 'local full-text search' if self.memory_fts else 'local keyword search'}

    def recall(self, text, recent='', limit=12):
        explicit = recall_intent(text)
        with self.connect() as db:
            found = {}
            def include(rows, relevance):
                for row in rows:
                    document = dict(row)
                    # Older versions saved these. They are not material for a chat.
                    if is_crisis(document['content']) or 'Figgy replied: “Handing that to the ' in document['content']:
                        continue
                    document['relevance'] = relevance
                    if explicit and document['kind'] == 'episode':
                        # Broad personal recall benefits from several distinct moments,
                        # rather than spending the budget on one long old bot response.
                        document['context_content'] = compact(document['content'].split(' Figgy replied:')[0], 160)
                    found.setdefault(document['id'], document)

            def search(terms, relevance, count, kind='%'):
                if terms and self.memory_fts:
                    expression = ' OR '.join('"' + term + '"' for term in terms)
                    include(db.execute('''SELECT m.* FROM memories_fts JOIN memories m ON m.id=memories_fts.rowid
                        WHERE memories_fts MATCH ? AND m.profile='local' AND m.kind LIKE ? ORDER BY bm25(memories_fts) LIMIT ?''',
                        (expression, kind, count)), relevance)
                elif terms:
                    matches = [row for row in db.execute("SELECT * FROM memories WHERE profile='local' AND kind LIKE ? ORDER BY updated_at DESC,id DESC", (kind,))
                               if set(terms) & set(re.findall(r'\w{3,}', row['content'].casefold()))]
                    include(matches[:count], relevance)

            include(db.execute("SELECT * FROM memories WHERE profile='local' AND (kind='preference' OR key='user_name') ORDER BY updated_at DESC,id DESC LIMIT 8"), 100)
            search(asked_facts(text), 30, 6, 'fact')
            search(search_terms(text), 20, limit)
            # The previous message helps with follow-ups, but must not drown out this one.
            search(search_terms(recent), 12, 3)
            if explicit:
                include(db.execute("SELECT * FROM memories WHERE profile='local' AND kind='fact' ORDER BY updated_at DESC,id DESC LIMIT 6"), 15)
                include(db.execute("SELECT * FROM memories WHERE profile='local' AND kind='episode' ORDER BY last_used_at IS NOT NULL,last_used_at,updated_at DESC,id DESC LIMIT 4"), 10)
            return list(found.values())[:limit]

    def delete_memory(self, identifier):
        with self.connect() as db:
            if not db.execute("DELETE FROM memories WHERE id=? AND profile='local'", (identifier,)).rowcount:
                raise JobError(404, 'Memory not found.')
