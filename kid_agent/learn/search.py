"""Screen public subjects and deliver at most one English Wikipedia article."""
from dataclasses import dataclass
from html.parser import HTMLParser
import re
from time import monotonic

from . import wikimedia as web

# Used for Learn input and screening suggested content, not Create input. Keep this
# question screen separate from the stricter rules for outgoing public topics.
SENSITIVE = re.compile(r'\b(?:suicide|kill myself|self.harm|porn|nudes?|sex|sexual|rape|gore|murder|shooting|bomb|terror|explosive|drug|fentanyl|my (?:full )?name|my (?:school|teacher|address|phone|password|mom|dad)|i am \d{1,2}|i live|i go to|abuse|credit card|address|phone number|password|social security|home alone)\b', re.I)
PRIVATE = re.compile(r'@|https?://|www\.|\d{3}[- ().]+\d{3}|[\x00-\x1f\x7f]')
UNSUITABLE = re.compile(r'\b(?:nsfw|nudity|naked|pornograph\w*|erotic|fetish|lingerie|pinup|blood(?:y)?|corpse|cadaver|'
                        r'mutilat\w*|behead\w*|execution|dissection|graphic violence|sexually explicit)\b', re.I)
_STOP = frozenset('a an and are as at be by can for from in into is it its of on or the to under with about '
                  'photo photos photograph picture image diagram illustration drawing view shows showing visible '
                  'does do how what why which when where who works this that these those'.split())
_QUESTION_START = re.compile(r'^(?:what|why|how|where|who|when|which|please|tell me|explain|can you|could you|'
                             r'do(?:es)? (?:a|an|the|you)|(?:is|are) (?:a|an|the|there))\b', re.I)


class SearchError(ValueError):
    pass


class SearchThrottled(SearchError):
    pass


def sensitive(text):
    return bool(SENSITIVE.search(text) or PRIVATE.search(text))


def unsuitable(text):
    # The harmless astronomical term appears in the lead of Lunar eclipse.
    return sensitive(text) or bool(UNSUITABLE.search(re.sub(r'\bblood moons?\b', 'lunar eclipse', text, flags=re.I)))


def topic(query):
    if (isinstance(query, str) and 3 <= len(query) <= 120 and not unsuitable(query)
            and re.fullmatch(r"[\w ’'–-]+", query) and not re.search(r'\d{3,}|_', query)):
        query = ' '.join(query.split())
        if (3 <= len(query) and len(query.split()) <= 10 and words(query) and not _QUESTION_START.search(query)
                and not re.search(r'\b(?:my|me|our|we|us|i)\b', query, re.I)):
            return query
    raise SearchError('Use a short public topic, not a whole question or private details.')


def word_sequence(value):
    result = []
    for word in re.findall(r'[^\W\d_]{2,}', value.casefold()):
        if word in _STOP:
            continue
        if len(word) > 3 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
            word = word[:-1]
        if word.startswith('germinat'):
            word = 'germinate'
        result.append('moon' if word == 'lunar' else word)
    return result


def words(value):
    return frozenset(word_sequence(value))


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = None

    def handle_starttag(self, tag, _attrs):
        if self.hidden:
            return
        if tag in ('script', 'style', 'template'):
            self.hidden = tag
        elif tag in ('p', 'br', 'div', 'li', 'tr'):
            self.parts.append(' ')

    def handle_endtag(self, tag):
        if self.hidden == tag:
            self.hidden = None
        elif not self.hidden and tag in ('p', 'div', 'li', 'tr'):
            self.parts.append(' ')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain(value, cap):
    if not isinstance(value, str):
        return ''
    parser = _PlainText()
    parser.feed(value[:cap * 12])
    parser.close()
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in ''.join(parser.parts)).split())[:cap].strip()


@dataclass(frozen=True)
class Article:
    page_id: int
    title: str
    url: str
    excerpt: str
    match: str = ''


def _rank(row):
    value = row.get('index')
    return value if type(value) is int and 1 <= value <= 3 else 4


def _article(row, wanted):
    page_id = row.get('pageid')
    if (not web.page_id(page_id) or row.get('ns') != 0 or 'missing' in row or 'invalid' in row
            or (isinstance(props := row.get('pageprops'), dict) and 'disambiguation' in props)):
        return None
    url = web.https_url(row.get('canonicalurl'), {web.WIKIPEDIA})
    title = plain(row.get('title'), 220)
    intro = plain(row.get('extract'), 930)
    if not url or not url.path.startswith('/wiki/') or url.query or not title or unsuitable(title) or unsuitable(intro):
        return None
    snippet = plain(row.get('snippet'), 350)
    section = plain(row.get('sectionsnippet') or row.get('sectiontitle'), 180)
    if unsuitable(snippet):
        snippet = ''
    if unsuitable(section):
        section = ''
    # A snippet alone is not a relevance signal when the title and intro are
    # available: arbitrary mentions in unrelated pages are common search hits.
    core = words(f'{title} {intro or snippet}')
    if len(wanted & core) < max(min(2, len(wanted)), (len(wanted) + 1) // 2) or not (intro or snippet):
        return None
    match = ' · '.join(part for part in (section, snippet) if part and part.casefold() not in intro.casefold())
    excerpt = (intro + ('\nSearch match: ' + match if match and intro else ''))[:1200].strip() if intro else snippet[:1200]
    return Article(page_id, title, url.geturl(), excerpt, match)


def article_body(page_id, *, deadline, allowed):
    """Fetch readable prose for one previously selected page, not its links or HTML."""
    try:
        data = web.api(web.WIKIPEDIA, dict(pageids=page_id, prop='extracts', explaintext=1,
                                          exsectionformat='wiki'), deadline, allowed)
    except web.Throttled as exc:
        raise SearchThrottled('Wikipedia is temporarily throttled.') from exc
    except web.NETWORK_ERRORS as exc:
        raise SearchError('Wikipedia article text could not be read.') from exc
    for row in web.pages(data):
        if row.get('pageid') != page_id or row.get('ns') != 0 or not isinstance(row.get('extract'), str):
            continue
        lines, headings, size = [], [], 0
        for raw in row['extract'].splitlines():
            line = plain(raw, len(raw))
            if not line:
                continue
            if unsuitable(line):
                line = '[Passage omitted]'
            heading = re.fullmatch(r'(={2,6})\s*(.+?)\s*\1', line)
            if heading and len(headings) < 100:
                headings.append({'heading': heading[2][:100], 'offset': size})
            lines.append(line)
            size += len(line) + 1
        if lines:
            return '\n'.join(lines), headings
    raise SearchError('Wikipedia article text is unavailable.')


def search(query, *, deadline=None, allowed=lambda: True):
    query = topic(query)
    deadline = min(deadline if deadline is not None else float('inf'), monotonic() + 8)
    try:
        data = web.api(web.WIKIPEDIA, dict(generator='search', gsrsearch=query, gsrnamespace=0, gsrlimit=3,
                       gsrprop='snippet|sectionsnippet|sectiontitle', prop='info|pageprops|extracts', inprop='url',
                       redirects=1, ppprop='disambiguation', exintro=1, explaintext=1, exlimit=3, exchars=930), deadline, allowed)
        wanted = words(query)
        for row in sorted(web.pages(data), key=_rank)[:3]:
            if (article := _article(row, wanted)) is not None:
                return article if allowed() and monotonic() < deadline else None
        return None
    except web.Throttled as exc:
        raise SearchThrottled('Wikipedia is temporarily throttled.') from exc
    except TimeoutError as exc:
        raise SearchError('Wikipedia lookup timed out.') from exc
    except (*web.NETWORK_ERRORS, TypeError) as exc:
        raise SearchError('Wikipedia lookup could not be completed.') from exc
