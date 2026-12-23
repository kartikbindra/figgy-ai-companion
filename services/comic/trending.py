"""Once a day, turn the pages India reads most on Wikipedia into short reference notes. Sends nothing about the user."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from services.comic.references import TRENDING

LOGGER = logging.getLogger(__name__)
TOP = 'https://wikimedia.org/api/rest_v1/metrics/pageviews/top-per-country/IN/all-access/'
WIKI = 'https://en.wikipedia.org/w/api.php?'
PAGES, BATCH = 200, 20
TALKED_ABOUT = 12  # Only the most read titles come up without being named.
DAY = 86400
REFRESH, KEEP = 20 * 3600, 21 * DAY
OTHER_PAGES = re.compile(r'(?:Main_Page$|(?:Special|Wikipedia|Portal|File|Help|Category|Template|User|Talk|Draft|Module):|List_of|Lists_of|\d{4}_in_|Deaths_in)')
# What kind of page it is, by its short description, and what he might say that brings it up.
KINDS = (
    ('film', r'\bfilms?\b', ('movie', 'movies', 'film', 'cinema', 'theatre', 'watched')),
    ('show', r'\b(?:television|tv|web|streaming|reality|drama|anime)\b.*\b(?:series|show|season)\b|\bseason of\b', ('show', 'series', 'episode', 'binge', 'netflix')),
    ('cricket', r'\bcricket (?:tournament|season|series|league|competition|match)\b|\bpremier league season\b', ('cricket', 'ipl')),
    ('music', r'\b(?:song|single|album|soundtrack)\b', ('song', 'songs', 'music', 'album')),
    ('game', r'\bvideo game\b', ('game', 'games', 'gaming')),
    ('internet', r'\b(?:internet meme|meme|viral)\b', ('meme', 'memes', 'reels', 'viral')),
)
# "An Indian actor" gives a joke nothing to work with, and rumours about real people do not belong here.
PERSON = re.compile(r'\bborn\b|\b(?:actor|actress|singer|cricketer|rapper|comedian|musician|filmmaker|presenter|model|youtuber|influencer|producer|director)\b', re.I)
PLOT = re.compile(r'\b(?:follows|revolves|tells|centers on|centres on|centered|centred|focuses|depicts|about an?|in which|the story of|the plot)\b', re.I)
UNSUITABLE = re.compile(
    r'xxx|porn|\bsex|erotic|adult|nude|blue film|rape|murder|killing|killed|massacre|terror|militant|gangster|convict|arrest|accident|crash|suicide|assault|'
    r'scandal|\bdied\b|\bdeath|\bwar\b|politic|minister|election|party leader|activist|religio|devotional|mytholog|hindu|muslim|islam|christian|sikh|deity|'
    r'biographical|genocide|cancer|\bchild (?:actor|actress)', re.I)
DEAD = re.compile(r'\(?[^()]*\b\d{4}\s*[–-]\s*(?:[^()]*\b)?\d{4}\)')


def fetch(url):
    # A generic name. Nothing here identifies the user or this project.
    with urlopen(Request(url, headers={'User-Agent': 'PersonalFeedReader/1.0', 'Accept': 'application/json'}), timeout=15) as response:
        return json.loads(response.read(4_000_000))


def top_pages(get, now):
    """The newest list is one to three days old."""
    for back in (1, 2, 3):
        day = datetime.fromtimestamp(now, timezone.utc) - timedelta(days=back)
        try:
            rows = get(TOP + day.strftime('%Y/%m/%d'))['items'][0]['articles']
        except (OSError, ValueError, KeyError, IndexError):
            continue
        return [row['article'] for row in rows if row.get('project') == 'en.wikipedia' and not OTHER_PAGES.match(row['article'])][:PAGES]
    raise OSError('No recent list of popular pages.')


def note(page, year):
    """Return a note for a suitable page, or None."""
    title, description, extract = page.get('title', ''), page.get('description') or '', page.get('extract') or ''
    if not description or not extract or UNSUITABLE.search(' '.join((title, description, extract[:900]))) or DEAD.search(description):
        return None
    kind = next(((name, cues) for name, pattern, cues in KINDS if re.search(pattern, description, re.I)), None)
    if not kind or PERSON.search(description):
        return None
    name = re.sub(r'\s*\([^)]*\)', '', title).strip()
    text = extract.replace('\n', ' ')
    while re.search(r'\([^()]*\)', text):
        text = re.sub(r'\s*\([^()]*\)', '', text)
    fact = re.match(r'.{0,120}?\b(?:is|was|are)\s+((?:an?|the)\s.{20,}?[^.\s]{3,})\.(?:\s|$)', text)
    if not fact:
        return None
    end = fact.end()
    fact = fact[1].strip()
    if PERSON.search(fact[:40]):
        return None
    # The genre and the plot help a joke. The crew does not.
    fact = re.split(r',?\s+(?:(?:co-)?(?:written|directed|produced|created|developed)|based on|starring|that|which)\b', fact)[0].rstrip(' ,')
    plot = next((line.strip() for line in re.split(r'(?<=[a-z\d]\.)\s+(?=[A-Z])', text[end:]) if PLOT.search(line)), '')
    if 20 < len(plot) <= 220:
        fact += '. ' + plot.rstrip('.')
    years = [int(value) for value in re.findall(r'\b(?:19|20)\d\d\b', title + ' ' + description + ' ' + fact)]
    fresh = 'upcoming' in (description + fact).lower() or any(value >= year - 1 for value in years) or 'season' in description.lower()
    # A short one-word title such as "King" would match ordinary talk.
    cues = ([name.lower()] if len(name.split()) > 1 or len(name) > 6 else []) + (list(kind[1]) if fresh else [])
    return {'name': name, 'fact': fact, 'kind': kind[0], 'cues': cues} if cues else None


def keep_popular(found):
    for place, item in enumerate(found):
        if place < TALKED_ABOUT:
            item['fact'] += ', and one of the things India is reading about most this week'
        else:
            item['cues'] = [cue for cue in item['cues'] if cue == item['name'].lower()]
    return [item for item in found if item['cues']]


def refresh(get=fetch, now=None):
    now = time.time() if now is None else now
    titles, found = top_pages(get, now), []
    year = datetime.fromtimestamp(now, timezone.utc).year
    for start in range(0, len(titles), BATCH):
        query = {'action': 'query', 'format': 'json', 'formatversion': 2, 'redirects': 1, 'prop': 'description|extracts', 'exintro': 1,
                 'explaintext': 1, 'exlimit': BATCH, 'titles': '|'.join(titles[start:start + BATCH])}
        pages = get(WIKI + urlencode(query)).get('query', {}).get('pages', [])
        # The answer comes back in its own order.
        place = {title.replace('_', ' '): index for index, title in enumerate(titles[start:start + BATCH])}
        pages.sort(key=lambda page: place.get(page.get('title'), BATCH))
        found += [item for page in pages if (item := note(page, year))]
    found = keep_popular(found)
    kept = {item['name']: item for item in load() if item.get('until', 0) > now}
    kept.update({item['name']: {**item, 'until': now + KEEP} for item in found})
    TRENDING.parent.mkdir(parents=True, exist_ok=True)
    partial = TRENDING.with_suffix('.tmp')
    partial.write_text(json.dumps({'checked': now, 'source': 'Wikipedia, most read in India', 'items': list(kept.values())}, ensure_ascii=False, indent=1), encoding='utf-8')
    partial.replace(TRENDING)
    return found


def load(key='items'):
    try:
        return json.loads(TRENDING.read_text(encoding='utf-8'))[key]
    except (OSError, ValueError, KeyError, TypeError):
        return [] if key == 'items' else 0


def keep_fresh(closing):
    """Refresh once a day while the app is open. FIGGY_TRENDS=0 turns this off."""
    while os.environ.get('FIGGY_TRENDS', '1') == '1':
        if time.time() - load('checked') > REFRESH:
            try:
                refresh()
            except Exception as error:  # Figgy works without it.
                LOGGER.warning('Figgy could not update trending references: %s', error)
        if closing.wait(3600):
            return


if __name__ == '__main__':
    for item in refresh():
        print(f"{item['kind']:8} {item['name']}: {item['fact']}")
