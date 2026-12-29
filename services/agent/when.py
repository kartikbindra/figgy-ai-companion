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


def said(day, today):
    """The date as he would say it, with the exact day so that he can catch a mistake."""
    exact = f'{DAYS[day.weekday()].capitalize()} {day.day} {MONTHS[day.month - 1].capitalize()}' + (f' {day.year}' if day.year != today.year else '')
    return {0: 'today', 1: 'tomorrow, ' + exact, -1: 'yesterday, ' + exact}.get((day - today).days, exact)
