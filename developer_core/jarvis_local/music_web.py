"""Play music by name: "включи Rammstein", "поставь песню Nothing Else Matters".

The search runs on the owner's own SearXNG; the first YouTube result is opened in the default
browser, where the video starts by itself. No accounts, no API keys, nothing typed into pages.
If the search finds nothing, the YouTube search page for the query is opened instead.
"""
from __future__ import annotations
from urllib.parse import quote, urlsplit, parse_qs
from .session import Denied
from . import platforms

YOUTUBE_SEARCH = 'https://www.youtube.com/results?search_query='


def _watch_url(url):
    """Accept only real YouTube watch pages (https://www.youtube.com/watch?v=...)."""
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    if host not in ('www.youtube.com', 'youtube.com', 'm.youtube.com') or parts.path != '/watch':
        return None
    vid = (parse_qs(parts.query).get('v') or [''])[0]
    if not vid or not all(c.isalnum() or c in '-_' for c in vid):
        return None
    return 'https://www.youtube.com/watch?v=' + vid


def find_track(query, search):
    """First YouTube watch link for the query, or None."""
    for r in search(query + ' site:youtube.com', limit=8) + search(query + ' youtube', limit=8):
        url = _watch_url(r.get('url', ''))
        if url:
            return {'url': url, 'title': r.get('title', '')[:120]}
    return None


def play(session, query, search=None, opener=None):
    from .web_answer import search as default_search
    search = search or default_search
    opener = opener or platforms.open_path
    query = (query or '').strip(' «»"')
    if not 2 <= len(query) <= 200:
        raise Denied('Что включить? Скажите название: «включи Rammstein»')
    session.confirm({'task': 'music-play', 'query': query, 'sent_to': 'SearXNG -> YouTube'})
    try:
        hit = find_track(query, search)
    except Denied:  # SearXNG down: still open the search page, music is one click away
        hit = None
    url = hit['url'] if hit else YOUTUBE_SEARCH + quote(query)
    opener(url)
    title = hit['title'] if hit else query
    return {'status': 'PASS', 'url': url, 'title': title,
            'speech': ('Включаю: %s.' % title) if hit else 'Открыл поиск на YouTube: %s.' % query}
