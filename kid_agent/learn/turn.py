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

    @property
    def sources(self):
        return tuple({'title': article.title, 'url': article.url}
                     for _, article in self.articles.values())

    def call(self, name, args):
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
        if key not in self.cache:
            if self.throttled:
                raise search.SearchThrottled('Wikipedia is temporarily throttled.')
            start = monotonic()
            deadline = start + min(8, self.remaining)
            try:
                if self.remaining <= 0:
                    raise search.SearchError('Wikipedia lookup time budget reached.')
                self.cache[key] = self.searcher(query, deadline=deadline, allowed=self.allowed)
            except search.SearchError as exc:
                self.throttled = isinstance(exc, search.SearchThrottled)
                self.cache[key] = exc
            finally:
                self.remaining -= monotonic() - start
        article = self.cache[key]
        if not self.allowed():
            raise ValueError('Wikipedia permission was withdrawn.')
        if isinstance(article, search.SearchError):
            raise article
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
