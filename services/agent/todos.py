"""His to-do list, in the desktop's own database."""
from datetime import date


class Todos:
    def __init__(self, connect):
        """`connect` opens a database transaction, like Store.connect."""
        self.connect = connect
        with connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS todos (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, due TEXT,
                          done_at TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')

    def open(self):
        """Unfinished to-dos, the most urgent first."""
        with self.connect() as db:
            rows = db.execute('SELECT id, text, due FROM todos WHERE done_at IS NULL ORDER BY due IS NULL, due, id').fetchall()
        return [{'id': row['id'], 'text': row['text'], 'due': date.fromisoformat(row['due']) if row['due'] else None} for row in rows]

    def add(self, text, due=None):
        with self.connect() as db:
            return db.execute('INSERT INTO todos (text, due) VALUES (?, ?)', (text, due and due.isoformat())).lastrowid

    def change(self, identifier, text, due):
        with self.connect() as db:
            db.execute('UPDATE todos SET text=?, due=? WHERE id=?', (text, due and due.isoformat(), identifier))

    def finish(self, identifier):
        with self.connect() as db:
            db.execute('UPDATE todos SET done_at=CURRENT_TIMESTAMP WHERE id=?', (identifier,))

    def remove(self, identifier):
        with self.connect() as db:
            db.execute('DELETE FROM todos WHERE id=?', (identifier,))
