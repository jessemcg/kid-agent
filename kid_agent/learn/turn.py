from . import pictures, search


class Evidence:
    def __init__(self, tavily, question, searcher=search.search):
        self.allowed = tavily and not search.sensitive(question)
        self.state = ('Tavily search is off. This explanation is unverified.' if not tavily else
                      'No verified sources for this explanation.')
        if tavily and not self.allowed:
            self.state = 'Personal or sensitive questions are not sent to search.'
        self.attempts = 0
        self.sources = []
        self.searcher = searcher
        self.index = pictures.pictures()
        self.offered = {}
        self.picture = None

    def call(self, name, args):
        if name == 'search_topic':
            if not self.allowed:
                raise ValueError(self.state)
            if self.attempts >= 2:
                raise ValueError('Two-search limit reached.')
            self.attempts += 1
            try:
                entries = self.searcher(args.get('query'))
            except search.SearchError as exc:
                if not self.sources:
                    self.state = f'{exc} This explanation is unverified.'
                raise
            result = []
            for row in entries:
                existing = next((s for s in self.sources if s['url'] == row['url']), None)
                source = existing or {'id': len(self.sources) + 1, **row}
                if not existing:
                    self.sources.append(source)
                result.append(source)
            self.state = 'Researched answer · Sources below' if self.sources else 'No suitable sources found. This explanation is unverified.'
            return result
        if name == 'picture_options':
            query = search.topic(args.get('query'))
            self.offered = {p['id']: p for p in pictures.matches(query, self.index)}
            return [{k: p[k] for k in ('id', 'alt', 'credit')} for p in self.offered.values()]
        if name == 'choose_picture':
            self.picture = self.offered.get(args.get('id'))
            if self.picture is None:
                raise ValueError('Choose an offered picture ID.')
            return self.picture['alt']
        raise ValueError('Unknown tutor action.')
