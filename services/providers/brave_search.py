"""Bounded web search for explicit Figgy tool requests."""
from html import unescape
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from services.inference.jobs import JobError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def plain(value, limit):
    if not isinstance(value, str):
        return ''
    return unescape(re.sub(r'<[^>]*>', '', value)).strip()[:limit]


def search(query):
    if not isinstance(query, str) or not 0 < len(query.strip()) <= 400:
        raise ValueError('Enter a search query between 1 and 400 characters.')
    key = os.environ.get('BRAVE_SEARCH_API_KEY', '').strip()
    if not key:
        raise JobError(503, 'Set BRAVE_SEARCH_API_KEY and restart Figgy to enable web search.')
    params = urlencode({'q': query.strip(), 'count': 5, 'safesearch': 'strict', 'text_decorations': 'false'})
    request = Request(f'https://api.search.brave.com/res/v1/web/search?{params}', headers={
        'Accept': 'application/json', 'X-Subscription-Token': key,
    })
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            payload = json.loads(response.read(1_000_000))
    except HTTPError as error:
        if error.code == 429:
            raise JobError(429, 'The search provider rate limit was reached. Try again later.') from None
        if error.code in (401, 403):
            raise JobError(503, 'The search provider rejected the API key. Check BRAVE_SEARCH_API_KEY.') from None
        raise JobError(502, 'The search provider could not complete this request.') from None
    except (URLError, OSError, ValueError):
        raise JobError(502, 'The search provider is unavailable. Try again later.') from None
    web = payload.get('web') if isinstance(payload, dict) else None
    rows = web.get('results', []) if isinstance(web, dict) else []
    if not isinstance(rows, list):
        raise JobError(502, 'The search provider returned an unreadable response.')
    results = []
    for row in rows[:5]:
        if not isinstance(row, dict):
            continue
        url = row.get('url', '')
        if not isinstance(url, str) or not 0 < len(url) <= 4096:
            continue
        try:
            parsed = urlsplit(url)
            valid_url = parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username and not parsed.password
        except ValueError:
            continue
        title = plain(row.get('title'), 220)
        if valid_url and title:
            results.append({'title': title, 'url': url, 'snippet': plain(row.get('description'), 480),
                            'age': plain(row.get('age'), 100)})
    return results
