"""A journal in memory that answers like the real one, for tests. Nothing here touches his own journal."""
from datetime import date, timedelta
from uuid import NAMESPACE_URL, uuid5

from services.inference.work import JobError


TODAY = date(2026, 12, 29)


class FakeJournal:
    def __init__(self):
        self.calls, self.broken = [], None
        self.tags = [self.row('tag', name, name=name, color=None) for name in ('Acads', 'Reading', 'Sport')]
        self.entries, self.items, self.thoughts = [], [], []
        for back, text, tags in ((0, 'Revised thermodynamics for two hours.', {'Acads': 3}), (1, 'Played football with Rohan.', {'Sport': 4}),
                                 (2, 'Did nothing useful.', {}), (4, 'Finished the control systems assignment.', {'Acads': 5}), (33, 'Long run by the canal.', {'Sport': 2})):
            self.add_entry(str(TODAY - timedelta(back)), text, [{'tagId': self.tag(name)['id'], 'value': value} for name, value in tags.items()])
        for kind, text, done in (('shopping', 'Eggs', False), ('shopping', 'Phone charger', False), ('shopping', 'Soap', True), ('books_to_read', 'Dune', False),
                                 ('books_to_read', 'Atomic Habits', False), ('books_read', 'Sapiens', False), ('todo', 'Fix the bicycle', False)):
            self.add_list_item(kind, text)['is_completed'] = done
        self.add_thought('Small breaks help me focus.')
        self.before = self.state()

    def row(self, *key, **fields):
        return {'id': str(uuid5(NAMESPACE_URL, '/'.join(map(str, key)))), 'created_at': '2026-12-20T10:00:00+00:00', **fields}

    def tag(self, name):
        return next(tag for tag in self.tags if tag['name'] == name)

    def state(self):
        return ([(entry['date'], entry['content']) for entry in self.entries], [(item['type'], item['content'], item['is_completed']) for item in self.items],
                [thought['content'] for thought in self.thoughts], [tag['name'] for tag in self.tags])

    def __call__(self, name, /, **values):
        self.calls.append(name)
        if self.broken and (self.broken[0] in (name, 'all')):
            raise JobError(self.broken[1], 'It broke.')
        return getattr(self, name)(**values)

    def list_tags(self):
        return {'tags': self.tags}

    def add_tag(self, name, color=None):
        self.tags.append(self.row('tag', name, name=name, color=color))
        return self.tags[-1]

    def list_entries(self, startDate, endDate, offset=0, limit=25):
        found = sorted((entry for entry in self.entries if startDate <= entry['date'] <= endDate), key=lambda entry: entry['date'], reverse=True)
        return {'entries': found[offset:offset + limit], 'nextOffset': offset + limit if len(found) > offset + limit else None}

    def add_entry(self, date, content=None, tags=()):
        rows = [{'id': 'x', 'tag_id': tag['tagId'], 'value': tag['value'], 'tags': next(known for known in self.tags if known['id'] == tag['tagId'])} for tag in tags]
        self.entries.append(self.row('entry', len(self.entries), date=date, content=content, entry_tags=rows))
        return {'id': self.entries[-1]['id'], 'date': date, 'content': content, 'tags': list(tags)}

    def list_items(self, type, offset=0, limit=25):
        found = sorted((item for item in self.items if item['type'] == type), key=lambda item: item['is_completed'])
        return {'items': found[offset:offset + limit], 'nextOffset': offset + limit if len(found) > offset + limit else None}

    def add_list_item(self, type, content):
        self.items.append(self.row('item', len(self.items), type=type, content=content, is_completed=False))
        return self.items[-1]

    def update_list_item(self, id, type=None, completed=None):
        item = next(item for item in self.items if item['id'] == id)
        item.update({**({'type': type} if type else {}), **({} if completed is None else {'is_completed': completed})})
        return dict(item)

    def add_thought(self, content):
        self.thoughts.append(self.row('thought', len(self.thoughts), year=2026, content=content))
        return {key: self.thoughts[-1][key] for key in ('id', 'year', 'created_at')}

    def analyze_activity(self, startDate, endDate, includeDaily=False):
        daily, monthly, tags = {}, {}, {}
        for entry in self.entries:
            if not startDate <= entry['date'] <= endDate:
                continue
            total = sum(tag['value'] or 0 for tag in entry['entry_tags'])
            for group, key, name in ((daily, entry['date'], 'date'), (monthly, entry['date'][:7], 'month')):
                row = group.setdefault(key, {name: key, 'entries': 0, 'totalValue': 0})
                row['entries'] += 1
                row['totalValue'] += total
            for tag in entry['entry_tags']:
                row = tags.setdefault(tag['tag_id'], {**tag['tags'], 'count': 0, 'totalValue': 0})
                row['count'] += 1
                row['totalValue'] += tag['value'] or 0
        return {'totalEntries': sum(day['entries'] for day in daily.values()), 'uniqueDays': len(daily), 'monthly': list(monthly.values()),
                'tags': [{**tag, 'avgValue': round(tag['totalValue'] / tag['count'], 1)} for tag in tags.values()], 'daily': list(daily.values())}
