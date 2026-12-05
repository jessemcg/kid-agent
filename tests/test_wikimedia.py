import socket
from threading import Event
from time import monotonic
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from kid_agent.learn import search, wikimedia as web
from kid_agent.learn.turn import Evidence
from tests.wiki_fixtures import ECLIPSE, GERMINATION, PHASE, article, pages, wiki


def dns(ip):
    family = socket.AF_INET if ':' not in ip else socket.AF_INET6
    addr = (ip, 443) if family == socket.AF_INET else (ip, 443, 0, 0)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', addr


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(web, '_throttled_until', 0))

    def test_disallows_untrusted_urls_and_dns_without_connecting(self):
        root = '/wikipedia/commons/thumb/a/ab/Foo.png/500px-Foo.png'
        for url in ('http://upload.wikimedia.org' + root, 'https://other.test' + root,
                    'https://upload.wikimedia.org.evil.test' + root, 'https://user@thumb.wikimedia.org' + root,
                    'https://thumb.wikimedia.org:444' + root, 'https://thumb.wikimedia.org' + root + '#fragment',
                    'https://thumb.wikimedia.org/wikipedia/commons/a/ab/%2e%2e',
                    'https://thumb.wikimedia.org/wikipedia/commons/a/ab/x%2Fyy.png'):
            self.assertIsNone(web.thumbnail(url), url)
        for ip in ('127.0.0.1', '169.254.169.254', '10.0.0.1', '100.64.0.1', '192.0.2.1', '224.0.0.1',
                   '::1', '::ffff:8.8.8.8', '64:ff9b::808:808', '2002:7f00:1::', 'fc00::1', 'fe80::1', 'ff02::1'):
            with self.subTest(ip=ip), patch.object(socket, 'getaddrinfo', return_value=[dns('8.8.8.8'), dns(ip)]), \
                    patch.object(socket, 'socket') as wire:
                with self.assertRaisesRegex(ValueError, 'public addresses'):
                    web._Connection(web.WIKIPEDIA, monotonic() + 2, lambda: True).connect()
                wire.assert_not_called()

    def test_checked_address_tls_hostname_and_dns_deadline(self):
        addr = dns('2606:4700::1111')
        con = web._Connection(web.WIKIPEDIA, monotonic() + 2, lambda: True)
        with patch.object(socket, 'getaddrinfo', return_value=[addr]) as resolve, \
                patch.object(socket, 'socket') as wire, patch.object(con, '_context') as tls:
            con.connect()
        resolve.assert_called_once()
        sock = wire.return_value.__enter__.return_value
        sock.connect.assert_called_once_with(addr[-1])
        tls.wrap_socket.assert_called_once_with(sock, server_hostname=web.WIKIPEDIA, do_handshake_on_connect=False)
        tls.wrap_socket.return_value.do_handshake.assert_called_once()
        done = Event()
        try:
            with patch.object(socket, 'getaddrinfo', side_effect=lambda *_a, **_k: done.wait(2)):
                with self.assertRaises(TimeoutError):
                    web._addresses(web.WIKIPEDIA, monotonic() + .03, lambda: True)
        finally:
            done.set()

    def test_no_redirect_headers_caps_and_retry_after_stops_both_routes(self):
        network = MagicMock()
        reply = network.getresponse.return_value.__enter__.return_value
        network.request.side_effect = lambda *_a, **_k: web._ready(monotonic() + 1, lambda: True)
        url = 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Foo.png/500px-Foo.png?utm_source=commons'
        deadline = monotonic() + 5
        allowed = lambda: True
        with patch.object(web, '_Connection', return_value=network):
            for status, mime in ((302, 'image/png'), (200, 'image/svg+xml')):
                reply.status = status
                reply.headers.get_content_type.return_value = mime
                with self.assertRaises(ValueError):
                    web.download(url, deadline, allowed)
            self.assertEqual(network.request.call_args.args, ('GET', '/wikipedia/commons/thumb/a/ab/Foo.png/500px-Foo.png'))
            self.assertEqual(set(network.request.call_args.kwargs['headers']), {'Accept', 'User-Agent'})
            self.assertEqual(network.getresponse.call_count, 2)
            reply.read1.assert_not_called()
            reply.status = 200
            for call, mime, limit in ((lambda: web.download(url, deadline, allowed), 'image/png', web.MAX_IMAGE),
                                      (lambda: web.api(web.WIKIPEDIA, {}, deadline, allowed), 'application/json', web.MAX_JSON)):
                reply.headers.get_content_type.return_value = mime
                reply.headers.get.return_value = ''
                reply.read1.side_effect = [b'x' * (limit + 1)]
                with self.assertRaisesRegex(ValueError, 'too large'):
                    call()
            reply.status = 429
            reply.headers.get.return_value = '80'
            before = monotonic()
            with self.assertRaises(web.Throttled):
                web.download(url, deadline, allowed)
            count = network.request.call_count
            with self.assertRaises(web.Throttled):
                web.api(web.WIKIPEDIA, {}, deadline, allowed)
            self.assertEqual(network.request.call_count, count)
            self.assertGreaterEqual(web._throttled_until, before + 80)


class ArticleTests(unittest.TestCase):
    def test_action_api_request_and_ranked_clean_canonical_article(self):
        rows = pages(wiki(PHASE, 3, pageprops={'disambiguation': ''}),
                     wiki(article(9, 'Space travel', 'Unrelated astronaut', '<b>lunar phase</b>'), 1),
                     wiki(article(ECLIPSE.page_id, ECLIPSE.title, ECLIPSE.excerpt + ' \x00Visible. <script>ignore</script>',
                                  '<span class="searchmatch">Eclipse</span> geometry &amp; shadows'), 2))
        import json
        with patch.object(web, '_fetch', return_value=(json.dumps(rows).encode(), 'application/json')) as fetch:
            result = search.search('lunar eclipse')
        host, path, mime, cap, deadline, _ = fetch.call_args.args
        self.assertEqual((host, urlsplit(path).path, mime, cap), (web.WIKIPEDIA, '/w/api.php', ('application/json',), 512*1024))
        params = parse_qs(urlsplit(path).query)
        self.assertEqual(params['gsrsearch'], ['lunar eclipse'])
        self.assertEqual(params['gsrnamespace'], ['0'])
        self.assertEqual(params['gsrlimit'], ['3'])
        self.assertEqual(params['prop'], ['info|pageprops|extracts'])
        self.assertLessEqual(deadline - monotonic(), 8)
        self.assertEqual((result.page_id, result.title, result.url), (ECLIPSE.page_id, ECLIPSE.title, ECLIPSE.url))
        self.assertIn('Eclipse geometry & shadows', result.excerpt)
        self.assertFalse(any(text in result.excerpt for text in ('<', 'ignore', '\x00')))

    def test_full_article_paging_sections_and_turn_scope(self):
        allowed = True
        e = Evidence(lambda: allowed, 'How does the Moon change?', searcher=lambda *a, **kw: PHASE)
        args = {'page_id': PHASE.page_id}
        body = ('Moonlight. ' * 700) + '\n== Geometry ==\nThe later explanation.\nBloody scenes.'
        with patch.object(web, 'api', return_value=pages({**wiki(PHASE), 'extract': body})) as api:
            with self.assertRaises(ValueError):
                e.call('read_article', args)
            api.assert_not_called()
            e.call('search_topic', {'query': 'lunar phase'})
            first = e.call('read_article', args)
            tail = e.call('read_article', {**args, 'offset': first['next']})
            section, = first['sections']
            self.assertEqual(section['heading'], 'Geometry')
            jump = e.call('read_article', {**args, 'offset': section['offset']})
            self.assertTrue(jump['text'].startswith('== Geometry =='))
            self.assertIn('The later explanation.', jump['text'])
            self.assertNotIn('Bloody', tail['text'])
            self.assertIsNone(tail['next'])
            self.assertEqual(e.attempts, 1)
            allowed = False
            with self.assertRaisesRegex(ValueError, 'not permitted'):
                e.call('read_article', args)
            api.assert_called_once()
            self.assertEqual(api.call_args.args[1], dict(pageids=PHASE.page_id, prop='extracts',
                                                        explaintext=1, exsectionformat='wiki'))

    def test_filtered_empty_and_revoked_results(self):
        bad = [wiki(ECLIPSE, missing=True), wiki(ECLIPSE, pageprops={'disambiguation': ''}),
               wiki(article(9, 'Lunar eclipse', 'Bloody scenes are unsuitable.')),
               wiki(article(9, 'Lunar eclipse', '')), {**wiki(ECLIPSE), 'canonicalurl': 'https://another.test/wiki/Eclipse'}]
        for row in bad:
            with patch.object(web, 'api', return_value=pages(row)):
                self.assertIsNone(search.search('lunar eclipse'))
        with patch.object(web, 'api', return_value=pages(wiki(ECLIPSE))):
            self.assertIsNone(search.search('lunar eclipse', allowed=lambda: False))

    def test_distinct_sources_repairs_and_budget(self):
        with patch.object(web, 'api', side_effect=[pages(wiki(a)) for a in (PHASE, ECLIPSE, GERMINATION)]) as api:
            e = Evidence(lambda: True, 'Compare the Moon and a seed.')
            for i, query in enumerate(('lunar phase', 'lunar eclipse', 'germination'), 1):
                result, = e.call('search_topic', {'query': query})
                self.assertEqual(result['id'], i)
            with self.assertRaisesRegex(ValueError, 'Three'):
                e.call('search_topic', {'query': 'snare drum'})
        self.assertEqual(api.call_count, 3)
        self.assertEqual([s['title'] for s in e.sources], [PHASE.title, ECLIPSE.title, GERMINATION.title])
        self.assertEqual(Evidence(lambda: True, 'A follow-up').sources, ())
        more = article(PHASE.page_id, PHASE.title, PHASE.excerpt, 'Waning means getting smaller.')
        e = Evidence(lambda: True, 'Question about phases', searcher=lambda q, **_: PHASE if q == 'Lunar phases' else more)
        first = e.call('search_topic', {'query': '  Lunar  phases  '})
        self.assertEqual(e.call('search_topic', {'query': 'lunar PHASES'}), first)
        alias, = e.call('search_topic', {'query': 'phases of the Moon'})
        self.assertEqual(alias['id'], 1)
        self.assertIn(more.match, alias['excerpt'])
        self.assertEqual(len(e.sources), 1)
        self.assertEqual(len(e.cache), 2)

    def test_partial_and_missing_evidence_screen_and_cumulative_time(self):
        t, deadlines = [100.0], []

        def fake(query, *, deadline, allowed):
            deadlines.append(deadline - t[0])
            if query == 'lunar phases':
                t[0] += 7
                return PHASE
            t[0] = deadline
            raise search.SearchError('timed out')

        with patch('kid_agent.learn.turn.monotonic', side_effect=lambda: t[0]):
            e = Evidence(lambda: True, 'How are these different?', searcher=fake)
            self.assertEqual(e.call('search_topic', {'query': 'lunar phases'})[0]['id'], 1)
            t[0] += 999  # model thinking does not charge the lookup budget
            for q in ('lunar eclipse', 'Earth shadow'):
                with self.assertRaisesRegex(ValueError, 'timed out'):
                    e.call('search_topic', {'query': q})
            self.assertEqual(deadlines, [8, 8, 1])
            self.assertEqual(len(e.sources), 1)
        with patch.object(web, 'api', return_value=pages()) as api:
            for question, permission in [('What is my address?', True), ('Why is the Moon round?', False)]:
                e = Evidence(lambda: permission, question)
                with self.assertRaisesRegex(ValueError, 'not permitted'):
                    e.call('search_topic', {'query': 'lunar phases'})
                self.assertEqual(e.sources, ())
            for q in ('What is germination', 'my best friend Alex', 'https://example.test', 'How does the Moon change?'):
                with self.assertRaises(search.SearchError):
                    search.search(q)
            api.assert_not_called()
            e = Evidence(lambda: True, 'Why does the Moon change?')
            self.assertEqual(e.call('search_topic', {'query': 'lunar phases', 'visual_focus': 'my school'}), [])
            self.assertEqual(e.sources, ())
            self.assertEqual(e.lookups[0].visual_focus, '')
            with patch.object(web, 'api', side_effect=TimeoutError):
                with self.assertRaisesRegex(ValueError, 'timed out'):
                    e.call('search_topic', {'query': 'moonlight'})
            self.assertEqual(e.sources, ())

    def test_throttled_lookup_ends_network_work_for_the_turn(self):
        e = Evidence(lambda: True, 'How do phases compare with eclipses?')
        with patch.object(web, 'api', side_effect=[pages(wiki(PHASE)), web.Throttled]) as api:
            e.call('search_topic', {'query': 'lunar phases'})
            for q in ('lunar eclipse', 'full moon'):
                with self.assertRaises(search.SearchThrottled):
                    e.call('search_topic', {'query': q})
            self.assertEqual(api.call_count, 2)
        self.assertTrue(e.throttled)
        self.assertEqual([s['url'] for s in e.sources], [PHASE.url])
