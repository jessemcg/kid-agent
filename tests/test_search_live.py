"""Opt-in public API smoke: only fixed synthetic educational topics, no Tutor."""
import os
import unittest

from kid_agent.learn import pictures, search
from kid_agent.learn.turn import Evidence, Lookup


@unittest.skipUnless(os.environ.get('KID_TEST_WIKIMEDIA') == '1', 'set KID_TEST_WIKIMEDIA=1 for public Wikimedia routes')
class WikimediaLive(unittest.TestCase):
    def test_public_articles_and_credited_decodable_pictures(self):
        def lookup(subjects, answer):
            evidence = Evidence(lambda: True, 'Synthetic API smoke test')
            for query, focus in subjects:
                result = evidence.call('search_topic', dict(query=query, visual_focus=focus))
                self.assertTrue(result, query)
                self.assertTrue(result[0]['url'].startswith('https://en.wikipedia.org/wiki/'))
            ctx = pictures.PictureContext(tuple(a for _, a in evidence.articles.values()), tuple(evidence.lookups), search.words(answer))
            return evidence, pictures.find_picture(ctx, set(), lambda: True)

        for subjects, answer, expected, illustrated in (
                ([('germination', 'germination stages')], 'Germination stages show a seed beginning to grow.',
                 ['Germination'], {'germinate', 'stage'}),
                ([('lunar phases', 'waxing crescent moon')], 'A waxing crescent Moon looks wider each night.',
                 ['Lunar phase'], {'waxing', 'crescent'}),
                ([('lunar phases', ''), ('lunar eclipse', 'lunar eclipse shadow')], 'A lunar eclipse happens in the shadow of Earth.',
                 ['Lunar phase', 'Lunar eclipse'], {'moon', 'eclipse'}),
                ([('snare drum', 'snare wires')], 'Snare wires vibrate beneath a snare drum.',
                 ['Snare drum'], {'snare', 'wire'})):
            with self.subTest(subjects=subjects):
                evidence, picture = lookup(subjects, answer)
                self.assertEqual([ref['title'] for ref in evidence.sources], expected)
                self.assertIsNotNone(picture, 'Inspect the live result; upstream files can change')
                meta = picture.metadata
                self.assertTrue(illustrated & search.words(f"{meta['title']} {meta['alt']}"), meta)
                self.assertTrue(meta['source'].startswith('https://commons.wikimedia.org/wiki/File:'))
                self.assertTrue(meta['license'] == 'Public domain' or (meta['credit'] and meta['license_url']))
                self.assertGreaterEqual(picture.pixbuf.get_width(), 80)
                print(f"Wikimedia smoke: {', '.join(expected)} → {meta['title']} ({meta['credit'] or 'artist not listed'}; {meta['license']})")
        self.assertEqual(search.search('phases of the Moon').page_id, search.search('lunar phases').page_id)

    def test_daytime_can_show_a_representative_article_image(self):
        article = search.search('daytime')
        self.assertIsNotNone(article)
        self.assertEqual(article.title, 'Daytime')
        context = pictures.PictureContext((article,), (Lookup('daytime', 'sunlight on one half of Earth', article.page_id),),
                                          search.words('About half of Earth faces the Sun and has daytime. A lamp and globe can show this.'))
        picture = pictures.find_picture(context, set(), lambda: True)
        self.assertIsNotNone(picture)
        self.assertTrue(picture.metadata['credit'])
        self.assertTrue(picture.metadata['source'].startswith('https://commons.wikimedia.org/wiki/File:'))
        print(f"Wikimedia smoke: Daytime → {picture.metadata['title']} ({picture.metadata['credit']}; {picture.metadata['license']})")
