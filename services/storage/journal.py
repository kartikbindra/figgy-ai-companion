"""The journal built into Figgy, for everybody who has no life.md. It lives in the desktop's own database and never leaves the computer.

`call` answers like the tools of life.md, so services/agent/journal.py works with either one. The panel in the window uses the rest.
"""
from datetime import date, timedelta
import re
import uuid

from services.inference.work import JobError

LISTS = ('shopping', 'books_to_read', 'books_read')  # Tasks have their own list, in services/agent/todos.py.
TITLES = {'shopping': 'Shopping list', 'books_to_read': 'Books to read', 'books_read': 'Books read'}
ACTIONS = {'list_entries', 'add_entry', 'list_tags', 'add_tag', 'list_items', 'add_list_item', 'update_list_item', 'analyze_activity'}
PAGE = 30
MOST_TAGS = 50


def wrong(message):
    return JobError(400, message)


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise wrong('Write the day as YYYY-MM-DD.') from None


def text(value, most, what):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= most:
        raise wrong(f'Write {what} of 1 to {most:,} characters.')
    return value.strip()


def number(value):
    return int(value) if value == int(value) else value


class BuiltInJournal:
    def __init__(self, connect, today=date.today):
        """`connect` opens a database transaction, like Store.connect."""
        self.connect, self.today = connect, today
        with connect() as db:
            for statement in (
                    '''CREATE TABLE IF NOT EXISTS journal_entries (id TEXT PRIMARY KEY, date TEXT NOT NULL, content TEXT,
                       created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''',
                    'CREATE INDEX IF NOT EXISTS journal_entries_by_date ON journal_entries(date)',
                    'CREATE TABLE IF NOT EXISTS journal_tags (id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, color TEXT)',
                    '''CREATE TABLE IF NOT EXISTS journal_entry_tags (
                       entry_id TEXT NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
                       tag_id TEXT NOT NULL REFERENCES journal_tags(id) ON DELETE CASCADE, value REAL, PRIMARY KEY (entry_id, tag_id))''',
                    '''CREATE TABLE IF NOT EXISTS journal_items (id TEXT PRIMARY KEY, type TEXT NOT NULL, content TEXT NOT NULL,
                       is_completed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)'''):
                db.execute(statement)

    # What a job uses. The names and answers are those of life.md.

    def call(self, name, /, **arguments):
        if name not in ACTIONS:
            raise wrong('This journal cannot do that.')
        return getattr(self, name)(**arguments)

    def _entries(self, db, where='1', values=(), limit=-1, offset=0):
        rows = db.execute(f'SELECT * FROM journal_entries WHERE {where} ORDER BY date DESC, rowid DESC LIMIT ? OFFSET ?', (*values, limit, offset)).fetchall()
        entries = {row['id']: {'id': row['id'], 'date': row['date'], 'content': row['content'], 'created_at': row['created_at'], 'entry_tags': []} for row in rows}
        # In parts, because SQLite takes a limited number of values at once.
        keys = list(entries)
        for start in range(0, len(keys), 500):
            part = keys[start:start + 500]
            for row in db.execute(f'''SELECT link.*, tag.name, tag.color FROM journal_entry_tags link JOIN journal_tags tag ON tag.id=link.tag_id
                                      WHERE link.entry_id IN ({','.join('?' * len(part))}) ORDER BY link.rowid''', part):
                entries[row['entry_id']]['entry_tags'].append({
                    'tag_id': row['tag_id'], 'value': None if row['value'] is None else number(row['value']),
                    'tags': {'id': row['tag_id'], 'name': row['name'], 'color': row['color']}})
        return list(entries.values())

    @staticmethod
    def _page(name, rows, offset, limit):
        return {name: rows[:limit], 'nextOffset': offset + limit if len(rows) > limit else None}

    def list_entries(self, startDate, endDate, offset=0, limit=25):
        with self.connect() as db:
            rows = self._entries(db, 'date BETWEEN ? AND ?', (day(startDate), day(endDate)), limit + 1, offset)
        return self._page('entries', rows, offset, limit)

    def add_entry(self, date, content=None, tags=()):
        date, identifier = day(date), str(uuid.uuid4())
        content = text(content, 10_000, 'an entry') if content is not None else None
        tags = list(tags)
        if len(tags) > MOST_TAGS or len({tag['tagId'] for tag in tags}) != len(tags):
            raise wrong('Choose each tag once.')
        for tag in tags:
            if tag['value'] is not None and not 0 <= tag['value'] <= 5:
                raise wrong('A score goes from 0 to 5.')
        with self.connect() as db:
            db.execute('INSERT INTO journal_entries (id, date, content) VALUES (?, ?, ?)', (identifier, date, content))
            for tag in tags:
                if not db.execute('SELECT 1 FROM journal_tags WHERE id=?', (tag['tagId'],)).fetchone():
                    raise wrong('A selected tag no longer exists.')
                db.execute('INSERT INTO journal_entry_tags VALUES (?, ?, ?)', (identifier, tag['tagId'], tag['value']))
        return {'id': identifier, 'date': date, 'content': content, 'tags': tags}

    def list_tags(self):
        with self.connect() as db:
            return {'tags': [dict(row) for row in db.execute('SELECT * FROM journal_tags ORDER BY name COLLATE NOCASE')]}

    def add_tag(self, name, color=None):
        """Make a tag, or return the one that has this name already."""
        name = text(name, 80, 'a tag name')
        with self.connect() as db:
            db.execute('INSERT INTO journal_tags VALUES (?, ?, ?) ON CONFLICT(name) DO NOTHING', (str(uuid.uuid4()), name, color))
            return dict(db.execute('SELECT * FROM journal_tags WHERE name=?', (name,)).fetchone())

    @staticmethod
    def _item(row):
        return {'id': row['id'], 'type': row['type'], 'content': row['content'], 'is_completed': bool(row['is_completed'])} if row else None

    def _kind(self, kind):
        if kind not in LISTS:
            raise wrong(f'There is no such list. Use one of: {", ".join(LISTS)}.')
        return kind

    def list_items(self, type, offset=0, limit=25):
        with self.connect() as db:
            rows = db.execute('SELECT * FROM journal_items WHERE type=? ORDER BY is_completed, rowid DESC LIMIT ? OFFSET ?', (type, limit + 1, offset)).fetchall()
        return self._page('items', [self._item(row) for row in rows], offset, limit)

    def add_list_item(self, type, content):
        content, identifier = text(content, 1000, 'an item'), str(uuid.uuid4())
        with self.connect() as db:
            db.execute('INSERT INTO journal_items (id, type, content) VALUES (?, ?, ?)', (identifier, self._kind(type), content))
        return {'id': identifier, 'type': type, 'content': content, 'is_completed': False}

    def update_list_item(self, id, type=None, completed=None):
        with self.connect() as db:
            if type is not None:
                db.execute('UPDATE journal_items SET type=? WHERE id=?', (self._kind(type), id))
            if completed is not None:
                db.execute('UPDATE journal_items SET is_completed=? WHERE id=?', (bool(completed), id))
            item = self._item(db.execute('SELECT * FROM journal_items WHERE id=?', (id,)).fetchone())
        if not item:
            raise wrong('This item no longer exists.')
        return item

    def analyze_activity(self, startDate, endDate, includeDaily=False):
        with self.connect() as db:
            entries = self._entries(db, 'date BETWEEN ? AND ?', (day(startDate), day(endDate)))
        days, months, tags = {}, {}, {}
        for entry in entries:
            total = sum(link['value'] or 0 for link in entry['entry_tags'])
            for group, key, name in ((days, entry['date'], 'date'), (months, entry['date'][:7], 'month')):
                row = group.setdefault(key, {name: key, 'entries': 0, 'totalValue': 0})
                row['entries'] += 1
                row['totalValue'] += total
            for link in entry['entry_tags']:
                tag = tags.setdefault(link['tag_id'], {**link['tags'], 'count': 0, 'totalValue': 0})
                tag['count'] += 1
                tag['totalValue'] += link['value'] or 0
        result = {'totalEntries': len(entries), 'uniqueDays': len(days), 'monthly': list(months.values()),
                  'tags': sorted(({**tag, 'avgValue': round(tag['totalValue'] / tag['count'], 1)} for tag in tags.values()), key=lambda tag: (-tag['count'], tag['name'].lower()))}
        return {**result, 'daily': list(days.values())} if includeDaily else result

    # What the note tool in the window uses, like the functions of services/providers/journal.py.

    def check_connection(self):
        return {'canWrite': True, 'builtIn': True}

    def save(self, kind, content):
        """Save a note. There is no Mindset Vault here, because nothing could show it again, so a thought becomes an entry too."""
        if kind not in ('progress', 'thought'):
            raise ValueError('Choose progress or thought.')
        saved = self.add_entry(self.today().isoformat(), text(content, 10_000, 'a note'))
        return {'id': saved['id'], 'date': saved['date']}

    # What the journal panel uses.

    def overview(self, words='', offset=0):
        """A page of entries, newest first, with everything else that the panel shows."""
        where, values = [], []
        for word in str(words).split()[:8]:
            like = '%' + re.sub(r'([\\%_])', r'\\\1', word) + '%'
            where.append(r'''(content LIKE ? ESCAPE '\' OR id IN (SELECT link.entry_id FROM journal_entry_tags link
                             JOIN journal_tags tag ON tag.id=link.tag_id WHERE tag.name LIKE ? ESCAPE '\'))''')
            values += [like, like]
        today = self.today()
        with self.connect() as db:
            rows = self._entries(db, ' AND '.join(where) or '1', values, PAGE + 1, offset)
            lists = {kind: [self._item(row) for row in db.execute('SELECT * FROM journal_items WHERE type=? ORDER BY is_completed, rowid DESC', (kind,))] for kind in LISTS}
            written = {row['date'] for row in db.execute('SELECT DISTINCT date FROM journal_entries WHERE date<=?', (today.isoformat(),))}
        back = 0 if today.isoformat() in written else 1  # Today is not over yet.
        streak = 0
        while (today - timedelta(back + streak)).isoformat() in written:
            streak += 1
        return {**self._page('entries', rows, offset, PAGE), 'lists': lists, 'tags': [tag['name'] for tag in self.list_tags()['tags']],
                'today': today.isoformat(), 'streak': streak, 'monthDays': sum(value.startswith(today.isoformat()[:7]) for value in written)}

    def write(self, content, date=None, tags=''):
        """An entry from the panel. Tags come as "Sport 4, Reading", and a new name makes a new tag."""
        content, chosen = text(content, 10_000, 'an entry'), {}
        for part in filter(None, (' '.join(part.split()) for part in str(tags or '').split(','))):
            name, score = re.fullmatch(r'#?(.+?)(?:\s+(\d(?:\.\d+)?))?', part).groups()
            if score and float(score) > 5:
                raise wrong('A score goes from 0 to 5.')
            chosen[name.lower()] = name[:1].upper() + name[1:], float(score) if score else None
        date = day(date) if date else self.today().isoformat()
        return self.add_entry(date, content, [{'tagId': self.add_tag(name)['id'], 'value': score} for name, score in chosen.values()])

    def delete(self, kind, id):
        """Only the panel can delete, after a second click there."""
        table = {'entry': 'journal_entries', 'item': 'journal_items'}.get(kind)
        if not table:
            raise wrong('Choose an entry or an item.')
        with self.connect() as db:
            tags = [row['tag_id'] for row in db.execute('SELECT tag_id FROM journal_entry_tags WHERE entry_id=?', (id,))]
            if not db.execute(f'DELETE FROM {table} WHERE id=?', (id,)).rowcount:
                raise wrong('That is already gone.')
            for tag in tags:  # A misspelt tag goes with the only entry that used it.
                db.execute('DELETE FROM journal_tags WHERE id=? AND id NOT IN (SELECT tag_id FROM journal_entry_tags)', (tag,))
        return {'deleted': True}

    def as_text(self):
        """Everything as one Markdown text, oldest day first."""
        with self.connect() as db:
            entries = self._entries(db)[::-1]
            lists = {kind: [self._item(row) for row in db.execute('SELECT * FROM journal_items WHERE type=? ORDER BY is_completed, rowid', (kind,))] for kind in LISTS}
        lines, last = ['# My Figgy journal', '', f'Saved on {self.today().isoformat()}.'], None
        for entry in entries:
            if entry['date'] != last:
                last = entry['date']
                lines += ['', f'## {last}']
            tags = ', '.join(link['tags']['name'] + (f' {link["value"]:g}' if link['value'] is not None else '') for link in entry['entry_tags'])
            lines += ['', entry['content'] or '(no text)', *([f'Tags: {tags}'] if tags else [])]
        for kind, items in lists.items():
            if items:
                lines += ['', f'## {TITLES[kind]}', '', *(f'- [{"x" if item["is_completed"] else " "}] {item["content"]}' for item in items)]
        return '\n'.join(lines) + '\n'
