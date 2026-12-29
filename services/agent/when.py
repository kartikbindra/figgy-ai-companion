"""Dates in his words. The model is poor at counting days, so code does it."""
from datetime import date, timedelta
import re


DAYS = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december')
MONTH = '(' + '|'.join(f'{name[:3]}(?:{name[3:]})?' if name != 'may' else name for name in MONTHS).replace('sep(?:tember)?', 'sept?(?:ember)?') + ')'
# Any sign that he spoke of a day at all.
MENTIONED = re.compile(r"\b(?:to(?:day|night|morrow)|day|week|weekend|month|year|deadline|due|" + '|'.join(f'{day[:3]}(?:{day[3:]})?' for day in DAYS)
                       + '|' + MONTH + r')\b|\d{1,2}[/-]\d{1,2}|\d(?:st|nd|rd|th)\b', re.I)

SPOKEN = re.compile(r'\b(?:\d{4}-\d\d?-\d\d?|(?:the )?day after tomorrow|today|tonight|tomorrow|next week|in a week|in \d{1,3} (?:day|week)s?|'
                    rf'\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {MONTH}(?:,? \d{{4}})?|{MONTH} \d{{1,2}}(?:st|nd|rd|th)?(?:,? \d{{4}})?|'
                    r'(?:(?:this|next|coming) )?(?:' + '|'.join(DAYS) + r'))\b', re.I)


NUMBERS = {name: number for number, name in enumerate(('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'), 1)} | {'couple of': 2}
DAY = (rf"(?:\d{{4}}-\d\d?-\d\d?|\d{{1,2}}(?:st|nd|rd|th)?(?: of)? {MONTH}(?:,? \d{{4}})?|{MONTH} \d{{1,2}}(?:st|nd|rd|th)?\b(?:,? \d{{4}})?|"
       r"(?:the )?day before yesterday|yesterday|today|\w+ days? ago|(?:(?:last|this|on) )?(?:" + '|'.join(DAYS) + r"))")
# The day an entry is for. "Yesterday was awful" is only part of what he writes.
FILED = re.compile(rf"\b(?:(?:journal|diary|entry) on|for|under|dated) ({DAY})\b|\b({DAY})['’]s (?:journal|diary|entry|page)\b", re.I)
# Times that have been, for reading or writing a journal.
PERIODS = re.compile(rf"\b(?:between {DAY} and {DAY}|{DAY} (?:to|until|till) {DAY}|since {DAY}|{DAY}|last night|(?:last|past|previous) \w+ (?:day|week|month)s?|"
                     rf"(?:this|last) (?:week|weekend|month|year)|the weekend|(?:(?:in|during|for|from|of) )(?:last )?{MONTH}(?: \d{{4}})?|in \d{{4}})\b", re.I)


def spoken(text, today):
    """The days he named."""
    return {day for found in SPOKEN.finditer(text) if (day := parse(found[0], today))}


def parse(text, today):
    """Return the date, or None when the words name no single day."""
    text = re.sub(r'^(?:by|on|due|before|until|for)\s+', '', text.strip().lower()).strip(' .')
    try:
        if re.fullmatch(r'\d{4}-\d\d?-\d\d?', text):
            return date(*map(int, text.split('-')))
        if text in ('today', 'tonight'):
            return today
        if text == 'tomorrow':
            return today + timedelta(1)
        if text in ('day after tomorrow', 'the day after tomorrow'):
            return today + timedelta(2)
        if text in ('next week', 'in a week'):
            return today + timedelta(7)
        if found := re.fullmatch(r'in (\d{1,3}) (day|week)s?', text):
            return today + timedelta(int(found[1]) * (7 if found[2] == 'week' else 1))
        if found := re.fullmatch(r'(?:(this|next|coming) )?(\w+)', text):
            day = next((i for i, name in enumerate(DAYS) if found[2] in (name, name[:3])), None)
            if day is not None:
                # "Next Friday" means different things to different people. The report always names the date.
                return today + timedelta((day - today.weekday() - 1) % 7 + 1)
        found = re.fullmatch(rf'(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {MONTH},?(?: (\d{{4}}))?', text)
        day, month, year = (found[1], found[2], found[3]) if found else (None, None, None)
        if not found and (found := re.fullmatch(rf'{MONTH} (\d{{1,2}})(?:st|nd|rd|th)?,?(?: (\d{{4}}))?', text)):
            day, month, year = found[2], found[1], found[3]
        if found:
            number = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month[:3]))
            result = date(int(year or today.year), number, int(day))
            return result if year or result >= today else date(today.year + 1, number, int(day))
    except ValueError:
        pass
    return None


def past(text, today):
    """A day that has been, for a journal. "Friday" is the last one, and a date without a year is never in the future."""
    text = re.sub(r'^(?:last|this|on|for|from|since|past)\s+', '', text.strip().lower()).strip(' .')
    if text == 'yesterday' or text == 'last night':
        return today - timedelta(1)
    if text in ('day before yesterday', 'the day before yesterday'):
        return today - timedelta(2)
    if found := re.fullmatch(r'(\w+) days? ago', text):
        return today - timedelta(NUMBERS.get(found[1]) or int(found[1])) if found[1] in NUMBERS or found[1].isdigit() else None
    if any(text in (name, name[:3]) for name in DAYS):
        return parse(text, today) - timedelta(7)
    day = parse(text, today)
    if day and day > today and not re.search(r'\d{4}', text):
        try:
            return day.replace(year=day.year - 1) if re.search(MONTH, text) else None
        except ValueError:
            return None
    return day


def period(text, today):
    """The first and last day of a time that has been, or None."""
    text = re.sub(r'^(?:in|for|during|over|from|the|of)\s+', '', re.sub(r'^(?:in|for|during|over|from|of)\s+', '', text.strip().lower())).strip(' .')
    monday, first = today - timedelta(today.weekday()), today.replace(day=1)
    before = first - timedelta(1)
    fixed = {'this week': (monday, today), 'last week': (monday - timedelta(7), monday - timedelta(1)), 'week': (today - timedelta(6), today),
             'this month': (first, today), 'last month': (before.replace(day=1), before), 'month': (first, today),
             'this year': (date(today.year, 1, 1), today), 'last year': (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)), 'year': (date(today.year, 1, 1), today)}
    if text in ('last weekend', 'the weekend', 'weekend', 'this weekend'):
        sunday = today - timedelta((today.weekday() - 6) % 7)
        return min(sunday - timedelta(1), today) if today.weekday() != 5 else today, today if today.weekday() == 5 else sunday
    if text in fixed:
        return fixed[text]
    if found := re.fullmatch(r'(?:last|past|previous) (\w+) (day|week|month)s?', text):
        count = NUMBERS.get(found[1]) or (int(found[1]) if found[1].isdigit() else 0)
        return (today - timedelta(count * {'day': 1, 'week': 7, 'month': 30}[found[2]] - 1), today) if 0 < count <= 366 else None
    if found := re.fullmatch(rf'(?:(this|last) )?{MONTH},?(?: (\d{{4}}))?', text):
        number = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(found[2][:3]))
        year = int(found[3]) if found[3] else today.year - (number > today.month or found[1] == 'last' and number == today.month)
        start = date(year, number, 1)
        return start, min((start + timedelta(31)).replace(day=1) - timedelta(1), max(today, start))
    if found := re.fullmatch(r'(\d{4})', text):
        return date(int(text), 1, 1), date(int(text), 12, 31)
    ends = re.split(r'\s+(?:to|until|till|and|through|-|–)\s+', re.sub(r'^between\s+', '', text))
    if text.startswith('since '):
        ends = [text[6:], 'today']
    if len(ends) == 2:
        start, end = past(ends[0], today), past(ends[1], today)
        return (start, end) if start and end and start <= end else None
    day = past(text, today)
    return (day, day) if day else None


def periods(text, today):
    """The different times in the past that he named."""
    found = [span for match in PERIODS.finditer(text) if (span := period(match[0], today)) and span[0] <= today]
    return list(dict.fromkeys(found))


def filed(text, today):
    """The day he wants an entry under, when he names one."""
    found = FILED.search(text)
    day = past(found[1] or found[2], today) if found else None
    return day if day and day <= today else None


def said(day, today):
    """The date as he would say it, with the exact day so that he can catch a mistake."""
    exact = f'{DAYS[day.weekday()].capitalize()} {day.day} {MONTHS[day.month - 1].capitalize()}' + (f' {day.year}' if day.year != today.year else '')
    return {0: 'today', 1: 'tomorrow, ' + exact, -1: 'yesterday, ' + exact}.get((day - today).days, exact)
