"""The journal's tools for a job: entries, tags, lists, books and the Mindset Vault.

The journal has no way to delete anything, so a wrong save would stay. That is why each save is checked against his own words first.
"""
import json
import re

from services.agent import when
from services.agent.base import Ask, Done, Refused, spec
from services.inference.work import JobError
from services.personality.private_labels import hide_private_name
from services.personality.pronouns import worded


PART = 1500  # Characters shown at once.
LISTS = {'todo': 'journal tasks', 'shopping': 'shopping list', 'books_to_read': 'list of books to read', 'books_read': 'list of books you have read'}
LIST = 'shopping, books to read, books read, or tasks'
PERIOD = 'His words, like today, yesterday, last week, this month, March, or 2026-03-01 to 2026-03-09'
SPECS = [
    spec('read_journal', 'Read what he wrote in his journal, with the tags and scores. Use it to summarise his days too.', ('period',), period=PERIOD, words='Only entries with these words', page='2, 3 and so on for more'),
    spec('journal_numbers', 'Only counts, not what he wrote: entries, days written, missed days, busiest day, and a total and average score for every tag.', ('period',), period=PERIOD),
    spec('add_journal_entry', 'Write a new entry in his journal. The app takes the day from his words.', ('text',), text='The entry in his own words, without the request around it',
         tags='Only tags he named, each with its score from 0 to 5 if he gave one, like: Sport 3, Reading'),
    spec('list_journal_tags', 'Show the tags of his journal.'),
    spec('add_journal_tag', 'Make a new journal tag.', ('name',), name='Tag name', color='Only if he gave a color, like #10b981'),
    spec('read_list', 'Read one of his lists.', ('list',), list=LIST, page='2, 3 and so on for more'),
    spec('add_to_list', 'Add one thing to one of his lists.', ('list', 'item'), list=LIST, item='One thing. Call again for the next one'),
    spec('change_list_item', 'Tick off a thing on one of his lists, untick it, or move it to another list.', ('item',), item='Its id like i3, or its name', done='yes or no', move_to='Only to move it: ' + LIST),
    spec('save_thought', 'Save a thought in his Mindset Vault. Nothing can read the vault.', ('text',), text='The thought in his own words, without the request around it'),
]
NAMES = {item['function']['name'] for item in SPECS}
# The journal built into Figgy has no vault, and its tasks are Figgy's own to-do list.
OWN_LIST = 'shopping, books to read, or books read'
OWN_SPECS = [json.loads(json.dumps(item).replace(LIST, OWN_LIST)) for item in SPECS if item['function']['name'] != 'save_thought']
SAVE = r'add|put|write|log|record|note|save|journal (?:that|this|about|how)|journal(?=\s*:)|jot|enter|make|store|keep|remember'
ASKED = {
    'add_journal_entry': SAVE,
    'add_journal_tag': r'tags?|categor(?:y|ies)|label',
    'add_to_list': SAVE + r'|need|buy|get|want|list|running out|out of|finished|read',
    'change_list_item': r'done|finish\w*|tick|untick|uncheck|complet\w*|cross|check|mark|bought|got|have|read|move|put|back|change|switch|not',
    'save_thought': SAVE,
}
# What he calls it. His private name for it turns into "journal" before this is used.
# "Book" alone is not enough: he also books tickets and returns library books.
ABOUT = re.compile(r"\b(?:journal|diary|(?:mindset )?vault|shopping|grocer(?:y|ies)|(?:reading|books?) list|books? to read|read books|books (?:i|on my|are|do i|have i)\b|"
                   # Without naming the journal. "What did I write in my essay?" is about a file.
                   r"what (?:did|have) i (?:write|written|log(?:ged)?)(?=\W*$| (?:last|this|yesterday|today|on (?:mon|tues|wednes|thurs|fri|satur|sun)day))|"
                   r"days (?:did|have) i (?:not )?(?:miss|skip|writ|log)\w*|mark (?:it|that|this|them) (?:as )?read|"
                   r"(?:which|what|how many) books|book as (?:read|done|finished)|tags?|my entr(?:y|ies)|(?:list|thing)s? to buy)\b", re.I)
# Words of the other tools. Without them a journal job gets only the journal's tools, which leaves the small model less to mix up.
OTHERS = re.compile(r"\b(?:files?|folders?|documents?|downloads|desktop|pdf|resume|to-?dos?|to-do list|recycle bin|computer|notes? file)\b|\.(?:txt|md|csv|docx)\b", re.I)
# The journal offers no way to do these.
DELETE = re.compile(r"\b(?:delete|remove|erase|get rid of|take .{1,40} off|clear|wipe|scrap)\b", re.I)
EDIT = re.compile(r"\b(?:edit|rewrite|reword|correct|fix|change|update|rename)\b.{0,40}\b(?:entry|entries|journal|thoughts?|vault|tags?)\b", re.I)
UNSURE = 'The journal did not confirm that, so I do not know if it was saved. Look there before you ask me again.'


def about(text):
    return bool(ABOUT.search(hide_private_name(text)))


ASKING = re.compile(r"^\W*(?:(?:hey|ok(?:ay)?|so|and|figgy|please|can you|could you)\W+)*(?:what|which|when|how|who|where|did|do|does|have|is|are|show|read|list|summari[sz]e|count|tell me)\b", re.I)


def not_a_note(text):
    """Whether the chat model picked the plain note tool for something only a job can do: a day, a tag, the to-do list or a question."""
    return bool(re.search(r'\btag(?:s|ged)?\b|\bscore\b|\btick\b|\b(?:mark|cross) (?:it|that|this|them) (?:as|off|done|read)\b|\bto-?do\b|\bmy list\b|\b(?:shopping|grocery|reading|book) list\b', text, re.I) or when.FILED.search(text) or ASKING.search(text))


def cannot(text, built_in=False):
    """The answer when he asks for something that the journal cannot do at all."""
    text = hide_private_name(text)
    if not about(text) or not alone(text):
        return ''
    if re.search(r'\bvault\b', text, re.I) and not re.search(rf'\b(?:{SAVE}|stick|drop)\b', text, re.I) and not DELETE.search(text) and not EDIT.search(text):
        if built_in:
            return 'There is no vault here. Your thoughts go into your journal, so ask me about that.'
        return 'I can only add to your Mindset Vault, not read it. Open it in the journal itself.'
    if built_in and (DELETE.search(text) or re.search(r'\b(?:entry|entries|journal|diary|tags?)\b', text, re.I) and EDIT.search(text)):
        return 'I never delete or rewrite your journal or lists myself. Say "Figgy, open my journal" and delete it there.'
    if re.search(r'\b(?:entry|entries|journal|diary|thoughts?|vault|tags?)\b', text, re.I) and (DELETE.search(text) or EDIT.search(text)):
        return 'I can only read your journal and add to it, not change or delete what is there. Open the journal itself for that.'
    return 'I cannot delete things from your lists, only tick them off or move them.' if DELETE.search(text) else ''


def alone(text):
    return not OTHERS.search(hide_private_name(text))


def tidy(text, limit):
    text = ' '.join((text or '').split())
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0] + '...'


def words(text):
    return re.findall(r"[^\W_]+", text.lower().replace("'", '').replace('’', ''))


class JournalTools:
    """Part of the toolbox. It needs `today`, `seen` and `journal`, which calls one of the journal's own tools."""

    def journal_setup(self, journal, built_in=False):
        self.journal, self.built_in = journal, built_in
        self.items, self.saved = {}, set()

    def ask_journal(self, name, write=False, /, **values):
        key = name, repr(sorted(values.items()))
        if write and key in self.saved:
            raise Refused('You just did exactly that. Go to the next step, or give the final answer.')
        try:
            result = self.journal(name, **values)
        except JobError as error:
            if error.status == 400:
                raise Refused(str(error)) from None
            unsure = write and error.status != 503
            raise Refused(UNSURE if unsure else str(error) if error.status == 503 else 'I could not read the journal just now.', final=True, unsure=unsure) from None
        if write:
            self.saved.add(key)
        return result

    def everything(self, name, field, most, /, **values):
        """All pages up to a limit, and whether there is more."""
        found, offset = [], 0
        while offset is not None and len(found) < most:
            result = self.ask_journal(name, offset=offset, limit=100, **values)
            found += result[field]
            offset = result['nextOffset']
        return found, offset is not None

    def paged(self, head, lines, page):
        pages, size = [[]], 0
        for line in lines:
            if pages[-1] and size + len(line) > PART:
                pages.append([])
                size = 0
            pages[-1].append(line)
            size += len(line) + 1
        number = int(found[0]) if (found := re.search(r'\d+', page)) else 1
        if not 1 <= number <= len(pages):
            raise Refused(f'There {"is" if len(pages) == 1 else "are"} only {len(pages)} page{"s" * (len(pages) != 1)}.')
        more = f'\n(page {number} of {len(pages)}. Ask for page {number + 1} for more.)' if number < len(pages) else ''
        return Done(head + '\n' + '\n'.join(pages[number - 1]) + more)

    def days(self, period, request, most):
        """The first and last day. His own words win over what the model made of them."""
        named = when.periods(request, self.today)
        found = named[0] if len(named) == 1 else when.period(period, self.today)
        if not found:
            raise Refused(f'"{period}" is not a period. Write it like "last week", or as 2026-03-01 to 2026-03-09.')
        start, end = found
        if (end - start).days > most:
            raise Refused(f'That is too long. Take {most} days or less.')
        return start, end, when.said(start, self.today) if start == end else f'{when.said(start, self.today)} to {when.said(end, self.today)}'

    def journal_tags(self):
        return self.ask_journal('list_tags')['tags']

    # Entries

    def read_journal(self, period, words=None, page='1', request=''):
        start, end, said = self.days(period, request, 3660)
        entries, more = self.everything('list_entries', 'entries', 300, startDate=start.isoformat(), endDate=end.isoformat())
        if words:
            wanted = words.lower().split()
            entries = [entry for entry in entries if all(word in (entry['content'] or '').lower() + ' ' + ' '.join(tag['tags']['name'].lower() for tag in entry['entry_tags'] if tag['tags']) for word in wanted)]
        about_words = f' with "{words}"' if words else ''
        if not entries:
            return Done(f'There is no journal entry{about_words} for {said}.' + (' Only the newest 300 entries were checked.' if more else ''))
        room = 1200 if len(entries) == 1 else 260
        lines = []
        for entry in entries:
            day = when.date.fromisoformat(entry['date'])
            tags = ', '.join(tag['tags']['name'] + (f" {tag['value']:g}" if tag['value'] is not None else '') for tag in entry['entry_tags'] if tag['tags'])
            lines.append(f"{when.said(day, self.today)} ({day}): {tidy(entry['content'], room) or 'no text'}" + (f' [tags: {tags}]' if tags else ''))
        self.seen += '\n' + '\n'.join(lines)
        return self.paged(f'{len(entries)}{" or more" if more else ""} journal entr{"y" if len(entries) == 1 else "ies"}{about_words} for {said}, newest first:', lines, page)

    def journal_numbers(self, period, request=''):
        start, end, said = self.days(period, request, 366)
        end = min(end, self.today)
        found = self.ask_journal('analyze_activity', startDate=start.isoformat(), endDate=end.isoformat(), includeDaily=True)
        if not found['totalEntries']:
            return Done(f'There is no journal entry for {said}.')
        length = (end - start).days + 1
        lines = [f"{said}: {found['totalEntries']} entries on {found['uniqueDays']} of {length} days, so {length - found['uniqueDays']} days without one."]
        best = max(found['daily'], key=lambda day: day['totalValue'])
        if length > 1 and best['totalValue']:
            lines.append(f"Busiest day: {when.said(when.date.fromisoformat(best['date']), self.today)}, score {best['totalValue']:g}.")
        if len(found['monthly']) > 1:
            lines += [f"{month['month']}: {month['entries']} entries, score {month['totalValue']:g}" for month in found['monthly']]
        lines += [f"Tag {tag['name']}: used {tag['count']} times, total score {tag['totalValue']:g}, average {tag['avgValue']:g}" for tag in found['tags']]
        return Done('\n'.join(lines))

    def own_words(self, text, request, question, run):
        """Save at once what he said himself. When the model added words of its own, show him first."""
        said = set(words(request + ' ' + self.seen)) | {'i', 'my', 'me', 'a', 'an', 'the', 'and', 'to', 'was', 'is', 'am', 'it', 'of', 'in', 'on', 'today'}
        added = [word for word in words(text) if word not in said]
        return Ask(question, run) if len(added) > max(1, len(words(text)) // 5) else run()

    def add_journal_entry(self, text, tags=None, request=''):
        date = when.filed(request, self.today) or self.today
        known = {tag['name'].lower(): tag for tag in self.journal_tags()} if tags else {}
        chosen, missing = {}, []
        for part in filter(None, re.split(r'\s*(?:,|;|\band\b)\s*', tags or '')):
            found = re.fullmatch(r'#?(.+?)(?:[\s:=(]+(\d(?:\.\d+)?)\s*(?:/ ?5|out of 5)?\)?)?', part.strip())
            name, score = found[1].strip(), found[2]
            if not set(words(name)) <= set(words(request)):
                continue  # A tag he did not name.
            if name.lower() not in known:
                if not self.built_in:
                    missing.append(name)
                    continue
                known[name.lower()] = {'id': None, 'name': name[:1].upper() + name[1:]}  # Made when the entry is saved.
            if score and not re.search(rf'(?<![\d.]){re.escape(score)}(?!\.?\d)', request):
                score = None
            if score and float(score) > 5:
                raise Refused('A score goes from 0 to 5.')
            chosen[name.lower()] = known[name.lower()], float(score) if score else None
        shown = ', '.join(tag['name'] + (f' {score:g}' if score is not None else '') for tag, score in chosen.values())
        said = when.said(date, self.today)
        tail = (f' Tags: {shown}.' if shown else '') + ''.join(f' There is no journal tag "{name}", so I left it out.' for name in missing)

        def run():
            links = [{'tagId': tag['id'] or self.ask_journal('add_tag', True, name=tag['name'])['id'], 'value': score} for tag, score in chosen.values()]
            result = self.ask_journal('add_entry', True, date=date.isoformat(), content=text, tags=links)
            if not result.get('id') or result.get('date') != date.isoformat():
                raise Refused(UNSURE, final=True, unsure=True)
            return Done('Saved.', f'Wrote in your journal for {said}: "{tidy(text, 200)}"{tail}', 'write')
        return self.own_words(text, request, f'Write this in your journal for {said}? "{tidy(text, 400)}"{tail}', run)

    def list_journal_tags(self):
        names = [tag['name'] for tag in self.journal_tags()]
        return Done(worded('His journal tags: ') + ', '.join(names) + '.' if names else 'There are no journal tags yet.')

    def add_journal_tag(self, name, color=None):
        if any(tag['name'].lower() == name.lower() for tag in self.journal_tags()):
            return Done('That tag exists already.', f'You already have a journal tag called "{name}".', 'add')
        if color and not re.fullmatch(r'#[\da-fA-F]{6}', color):
            color = None
        result = self.ask_journal('add_tag', True, name=name, color=color)
        return Done('Made it.', f'Made the journal tag "{result["name"]}".', 'add')

    # Lists

    def which(self, text):
        text = text.lower().replace('_', ' ')
        kind = next((kind for pattern, kind in ((r'to read|reading|wish', 'books_to_read'), (r'\bread\b|finished', 'books_read'), (r'book', 'books_to_read'),
                                                (r'shop|grocer|buy', 'shopping'), (r'task|to-?do|journal', 'todo')) if re.search(pattern, text)), None)
        if not kind or self.built_in and kind == 'todo':
            raise Refused(f'There is no such list. Use one of: {OWN_LIST if self.built_in else LIST}.')
        return kind

    def show_item(self, item):
        key = next((key for key, known in self.items.items() if known['id'] == item['id']), None) or f'i{len(self.items) + 1}'
        self.items[key] = item
        return f"{key}: {tidy(item['content'], 160)}{' (done)' if item['is_completed'] else ''}"

    def read_list(self, list, page='1'):
        kind = self.which(list)
        items, more = self.everything('list_items', 'items', 300, type=kind)
        done = sum(item['is_completed'] for item in items)
        if not items:
            return Done(worded(f'His {LISTS[kind].replace("you have", "he has")} is empty.'))
        head = worded(f'His {LISTS[kind].replace("you have", "he has")}: ') + f'{len(items) - done}{" or more" if more else ""}' + (f' open, {done} done' if done else '') + '.'
        lines = [self.show_item(item) for item in items]
        self.seen += '\n' + '\n'.join(lines)
        return self.paged(head, lines, page)

    def item(self, text):
        """The one item with this id or name."""
        if re.fullmatch(r'i\d+', text.lower()):
            if text.lower() in self.items:
                return self.items[text.lower()]
            raise Refused('That id is not from a result. Use read_list first and take the id from there.')
        wanted = [word for word in words(text) if word not in ('the', 'a', 'an', 'my', 'some')]
        found = []
        for kind in LISTS:
            found += [item for item in self.everything('list_items', 'items', 300, type=kind)[0] if wanted and set(wanted) <= set(words(item['content']))]
        exact = [item for item in found if words(item['content']) == words(text)]
        found = exact if len(exact) == 1 else [item for item in found if not item['is_completed']] or found
        if len(found) == 1:
            return found[0]
        if found:
            raise Refused('Which one of these? Use its id.\n' + '\n'.join(f"{self.show_item(item)}, {worded('on his')} {LISTS[item['type']]}" for item in found[:8]))
        raise Refused(f'Nothing called "{text}" is {worded("on his")} lists.')

    def add_to_list(self, list, item):
        kind = self.which(list)
        item = item[:1].upper() + item[1:1000]
        def open_item(kind):
            return next((old for old in self.everything('list_items', 'items', 300, type=kind)[0] if words(old['content']) == words(item) and not old['is_completed']), None)

        there = open_item(kind)
        if kind == 'books_read' and not there and (book := open_item('books_to_read')):
            return self.change_list_item(self.show_item(book).split(':')[0], done='yes')
        if there:
            self.show_item(there)
            return Done('That is already on the list. Do not add it again.', f'"{there["content"]}" was already on your {LISTS[kind]}.', 'add')
        result = self.ask_journal('add_list_item', True, type=kind, content=item)
        self.show_item(result)
        return Done(f'Added "{result["content"]}".', f'Added "{result["content"]}" to your {LISTS[kind]}.', 'add')

    def change_list_item(self, item, done=None, move_to=None):
        found = self.item(item)
        kind = self.which(move_to) if move_to else None
        finished = None if done is None else not re.match(r'n|false|un|open|0', done.lower())
        if kind == found['type']:
            kind = None
        if kind is None and finished is None:
            raise Refused('Say whether it is done, yes or no, or which list to move it to.')
        if found['type'] == 'books_to_read' and finished:
            kind, finished = 'books_read', None  # The journal itself does this when he ticks a book.
        if kind is None and found['is_completed'] == finished:
            return Done('It was like that already.', f'"{found["content"]}" was already {"ticked off" if finished else "open"}.', 'finish')
        changes = {**({'type': kind} if kind else {}), **({'completed': finished} if finished is not None else {})}
        result = self.ask_journal('update_list_item', True, id=found['id'], **changes)
        self.show_item(result)
        name, place = f'"{result["content"]}"', LISTS[result['type']]
        if kind:
            receipt = f'Moved {name} to your {place}' + ('' if finished is None else ' and ticked it off' if finished else ' and opened it again')
        else:
            receipt = f'Ticked off {name} on your {place}' if finished else f'Opened {name} again on your {place}'
        return Done('Done.', receipt + '.', 'move' if kind else 'finish')

    # Mindset Vault

    def save_thought(self, text, request=''):
        def run():
            result = self.ask_journal('add_thought', True, content=text)
            if not result.get('id') or type(result.get('year')) is not int:
                raise Refused(UNSURE, final=True, unsure=True)
            return Done('Saved.', f'Saved in your {result["year"]} Mindset Vault: "{tidy(text, 200)}"', 'write')
        return self.own_words(text, request, f'Save this in your Mindset Vault? "{tidy(text, 400)}"', run)
