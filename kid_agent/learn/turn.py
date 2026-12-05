"""Turn-local Wikipedia evidence, independent of the model's answer and links."""
from dataclasses import dataclass
from time import monotonic
import unicodedata

from . import search

UNCHECKED = 'Not checked against Wikipedia'


@dataclass(frozen=True)
class Lookup:
    topic: str
    visual_focus: str = ''
    page_id: int | None = None


class Evidence:
    def __init__(self, allowed, question, searcher=search.search):
        self.allowed = allowed
        self.personal = search.sensitive(question)
        self.attempts = 0
        self.remaining = 16.0
        self.throttled = False
        self.searcher = searcher
        self.articles = {}  # page ID → (stable source number, first delivered article)
        self.lookups = []
        self.cache = {}
        self.bodies = {}

    @property
    def sources(self):
        return tuple({'title': article.title, 'url': article.url}
                     for _, article in self.articles.values())

    def _fetch(self, cache, key, fetch):
        if key not in cache:
            if self.throttled:
                raise search.SearchThrottled('Wikipedia is temporarily throttled.')
            start = monotonic()
            try:
                if self.remaining <= 0:
                    raise search.SearchError('Wikipedia lookup time budget reached.')
                cache[key] = fetch(deadline=start + min(8, self.remaining), allowed=self.allowed)
            except search.SearchError as exc:
                self.throttled = isinstance(exc, search.SearchThrottled)
                cache[key] = exc
            finally:
                self.remaining -= monotonic() - start
        if not self.allowed():
            raise ValueError('Wikipedia permission was withdrawn.')
        result = cache[key]
        if isinstance(result, search.SearchError):
            raise result
        return result

    def call(self, name, args):
        if name == 'read_article':
            if self.personal or not self.allowed():
                raise ValueError('Wikipedia lookup is not permitted for this turn.')
            pid, offset = args.get('page_id'), args.get('offset', 0)
            if type(pid) is not int or pid not in self.articles or type(offset) is not int or offset < 0:
                raise ValueError('Use a page ID returned this turn and a valid offset.')
            text, headings = self._fetch(self.bodies, pid, lambda **kw: search.article_body(pid, **kw))
            if offset >= len(text):
                raise ValueError('Offset outside the article.')
            end = min(offset + 6000, len(text))
            return {'page_id': pid, 'text': text[offset:end], 'next': end if end < len(text) else None,
                    **({'sections': headings} if offset == 0 else {})}
        if name != 'search_topic':
            raise ValueError('Unknown Tutor action.')
        if self.attempts >= 3:
            raise ValueError('Three Wikipedia lookup attempts per answer.')
        self.attempts += 1
        if self.personal or not self.allowed():
            raise ValueError('Wikipedia lookup is not permitted for this turn.')
        query = search.topic(args.get('query'))
        focus = ''
        if 'visual_focus' in args:
            try:
                focus = search.topic(args['visual_focus'])
            except search.SearchError:
                pass  # Never let a rejected visual focus leave the app.
        self.lookups.append(Lookup(query, focus))  # can illustrate a safe miss
        key = unicodedata.normalize('NFKC', query).casefold().replace('’', "'").replace('–', '-')
        article = self._fetch(self.cache, key, lambda **kw: self.searcher(query, **kw))
        if article is None:
            return []
        self.lookups[-1] = Lookup(query, focus, article.page_id)
        number, first = self.articles.setdefault(article.page_id, (len(self.articles) + 1, article))
        excerpt = article.excerpt
        # Aliases may find a different passage in the same article. Preserve
        # the first citation and include the new evidence under the same ID.
        if article.match and article.match != first.match and article.match not in excerpt:
            excerpt = article.match + '\n' + excerpt
        return [{'id': number, 'page_id': first.page_id, 'title': first.title, 'url': first.url, 'excerpt': excerpt[:1200]}]
