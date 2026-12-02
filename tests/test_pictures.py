import unittest
from unittest.mock import patch

from kid_agent.learn import pictures, wikimedia as web
from kid_agent.learn.search import words
from kid_agent.learn.turn import Lookup
from tests.wiki_fixtures import DRUM, ECLIPSE, GERMINATION, PHASE, article, commons, embedded, pages, raster

DAYTIME = article(10304194, 'Daytime', 'About half of Earth faces the Sun. During daytime the sky is lit up.')
DAY_FOCUS = 'sunlight on one half of Earth'
DAY_ANSWER = 'At any one time, about half of Earth faces the Sun and has daytime. A lamp and globe can show this.'


def context(article, topic, focus, answer):
    return pictures.PictureContext((article,) if article else (), (Lookup(topic, focus, article.page_id if article else None),), words(answer))


class PictureSearch(unittest.TestCase):
    def test_waxing_crescent_relevant_even_when_first_other_and_last_supporting_lookup(self):
        ctx = pictures.PictureContext((ECLIPSE, PHASE, DRUM),
                                      (Lookup('lunar eclipse', 'Earth shadow', ECLIPSE.page_id),
                                       Lookup('lunar phases', 'waxing crescent moon', PHASE.page_id),
                                       Lookup('snare drum', '', DRUM.page_id)),
                                      words('The waxing crescent Moon gets wider each evening.'))
        images = embedded(PHASE, 'Waning crescent.png', 'Full moon.png', 'Waxing crescent moon icon.svg',
                          'Waxing crescent moon.png', *(f'Other {i}.png' for i in range(60)), lead='Moon phases.gif')
        good = commons(10, 'Waxing crescent moon.png')
        info = pages(commons(3, 'Waning crescent.png', 'Also called a waxing crescent'), commons(2, 'Full moon.png'), good)
        with patch.object(web, 'api', side_effect=[images, info]) as api, \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as fetch:
            picture = pictures.find_picture(ctx, set(), lambda: True)
        self.assertEqual(api.call_args_list[0].args[:2], (web.WIKIPEDIA, dict(pageids=PHASE.page_id,
                         prop='pageimages|images', pilicense='free', piprop='name', imlimit=50)))
        params = api.call_args_list[1].args[1]
        self.assertEqual(params['iiurlwidth'], 500)
        self.assertLessEqual(len(params['titles'].split('|')), 5)
        self.assertNotIn('icon', params['titles'])
        self.assertNotIn('.gif', params['titles'])
        self.assertEqual(fetch.call_args.args[0], good['imageinfo'][0]['thumburl'])
        self.assertEqual(picture.metadata['title'], 'Waxing crescent moon.png')
        self.assertEqual(picture.metadata['credit'], 'Fixture Artist')

    def test_does_not_fall_back_to_an_unidentified_frame_of_a_moon_phase_sequence(self):
        ctx = context(PHASE, 'lunar phases', 'waxing crescent moon', 'A waxing crescent Moon grows wider.')
        wrong_frame = 'Moon phase 0.svg'
        rows = pages(commons(1, wrong_frame, 'Moon Phase: New Moon', mime='image/svg+xml', mediatype='DRAWING'))
        crescent = commons(2, 'Waxing crescent moon.png')
        with patch.object(web, 'api', side_effect=[embedded(PHASE, wrong_frame), rows, pages(crescent)]), \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
            picture = pictures.find_picture(ctx, set(), lambda: True)
        self.assertEqual(picture.metadata['title'], 'Waxing crescent moon.png')
        download.assert_called_once()

    def test_answer_teaches_shadow_prefers_second_article(self):
        ctx = pictures.PictureContext((PHASE, ECLIPSE),
                                      (Lookup('lunar phases', '', PHASE.page_id),
                                       Lookup('lunar eclipse', 'Earth shadow', ECLIPSE.page_id)),
                                      words('Earth casts a shadow. The Moon passes into that shadow during an eclipse.'))
        with patch.object(web, 'api', return_value=pages()) as api:
            self.assertIsNone(pictures.find_picture(ctx, set(), lambda: True))
        self.assertEqual(api.call_args_list[0].args[1]['pageids'], ECLIPSE.page_id)
        self.assertEqual(api.call_args_list[1].args[1]['gsrsearch'], 'Earth shadow')

    def test_credited_germination_svg_rendered_as_png_beats_uncredited_lead(self):
        ctx = context(GERMINATION, 'germination', 'germination stages', 'Germination stages are how a seed starts growing.')
        lead, diagram = 'Germination stages.png', 'Seed stages.svg'
        info = pages(commons(1, lead, Artist='own work'),
                     commons(2, diagram, 'A diagram of germination stages', mime='image/svg+xml', mediatype='DRAWING'))
        with patch.object(web, 'api', side_effect=[embedded(GERMINATION, diagram, lead=lead), info]), \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
            picture = pictures.find_picture(ctx, set(), lambda: True)
        self.assertTrue(picture.metadata['diagram'])
        self.assertEqual(picture.metadata['source'], 'https://commons.wikimedia.org/wiki/File:Seed_stages.svg')
        self.assertEqual(picture.metadata['license_url'], 'https://creativecommons.org/licenses/by-sa/4.0/')
        self.assertEqual(download.call_args.args[0], info['query']['pages'][1]['imageinfo'][0]['thumburl'])

    def test_daytime_uses_a_representative_lead_when_the_exact_focus_is_missing(self):
        ctx = context(DAYTIME, 'daytime', DAY_FOCUS, DAY_ANSWER)
        lead = 'Sunrise over the lake.png'  # matches no words in the visual focus
        nonlead = 'Sky at noon.png'
        stray = 'Nebula.png'
        rows = pages(commons(1, lead), commons(2, nonlead, 'A daytime sky with white clouds'), commons(3, stray))
        data = embedded(DAYTIME, nonlead, stray, lead=lead)
        for seen, result in ((set(), lead), (frozenset({'file:' + lead.casefold()}), nonlead)):
            with self.subTest(result=result), patch.object(web, 'api', side_effect=[data, rows]) as api, \
                    patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
                picture = pictures.find_picture(ctx, seen, lambda: True)
                self.assertEqual(picture.metadata['title'], result)
                self.assertEqual(picture.metadata['credit'], 'Fixture Artist')
                self.assertEqual(api.call_count, 2)  # no separate Commons search is needed
                download.assert_called_once()

    def test_long_focus_backs_off_to_one_broad_commons_query_on_article_miss(self):
        ctx = context(DAYTIME, 'daytime', DAY_FOCUS, DAY_ANSWER)
        unrelated = commons(1, 'Nice landscape.png')
        broader = commons(2, 'Bright daytime sky.png')
        with patch.object(web, 'api', side_effect=[pages(), pages(unrelated, broader)]) as api, \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
            picture = pictures.find_picture(ctx, set(), lambda: True)
        self.assertEqual(picture.metadata['title'], 'Bright daytime sky.png')
        self.assertEqual(api.call_count, 2)
        self.assertEqual(api.call_args.args[1]['gsrsearch'], 'daytime')
        download.assert_called_once()

    def test_single_fallback_detail_limit_unsafe_video_and_seen(self):
        ctx = context(DRUM, 'snare drum', 'snare wires', 'Snare wires vibrate against the drumhead.')
        generic = commons(1, 'Snare drum.png')
        video = commons(2, 'Snare wires.png', mediatype='VIDEO', mime='video/webm')
        good = commons(3, 'Snare wires.png')
        with patch.object(web, 'api', side_effect=[embedded(DRUM), pages(video, generic, good)]) as api, \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
            p = pictures.find_picture(ctx, set(), lambda: True)
        self.assertEqual(p.metadata['title'], 'Snare wires.png')
        self.assertEqual(api.call_count, 2)
        self.assertEqual(api.call_args.args[1]['gsrsearch'], 'snare wires')
        download.assert_called_once()
        with patch.object(web, 'api', side_effect=[pages(), pages(good)]) as api, patch.object(web, 'download') as download:
            self.assertIsNone(pictures.find_picture(ctx, p.identities, lambda: True))
        self.assertEqual(api.call_count, 2)
        download.assert_not_called()

    def test_unsourced_pool_validates_files_metadata_license_and_hosts(self):
        ctx = context(None, 'snare drum', '', 'A snare drum has thin wires.')
        invalid = [commons(1, 'Snare drum.png', 'Bloody scene'), commons(2, 'Snare drum.png', Restrictions='Personality rights'),
                   commons(3, 'Snare drum.png', Categories='Commons deletion requests'), commons(4, 'Snare drum.png', Artist='unknown'),
                   commons(5, 'Snare drum.png', Artist='own work', Uploader='Not Artist'),
                   commons(6, 'Snare drum.png', License='cc-by-nc-4.0'),
                   commons(7, 'Snare drum.png', LicenseUrl='https://foreign.test/4.0/'),
                   commons(8, 'Snare drum.png', thumb='https://foreign.test/wikipedia/commons/a/ab/thing.png'),
                   commons(9, 'Snare drum.png', Categories='Copyright status disputed')]
        with patch.object(web, 'download') as get:
            for row in invalid:
                with self.subTest(row=row), patch.object(web, 'api', return_value=pages(row)) as api:
                    self.assertIsNone(pictures.find_picture(ctx, set(), lambda: True))
                    self.assertEqual(api.call_args.args[1]['gsrnamespace'], 6)
                    api.assert_called_once()
        get.assert_not_called()
        pd = commons(1, 'Snare drum.png', License='pd', LicenseShortName='Public domain', LicenseUrl='', Copyrighted='False')
        cc0 = commons(2, 'Snare drum.png', License='cc-zero', LicenseShortName='CC0 1.0',
                      LicenseUrl='https://creativecommons.org/publicdomain/zero/1.0/', Attribution='<b>Prescribed credit</b>')
        for row, expected in ((pd, 'Fixture Artist'), (cc0, 'Prescribed credit')):
            with patch.object(web, 'api', return_value=pages(row)), patch.object(web, 'download', return_value=(raster(), 'image/png')):
                self.assertEqual(pictures.find_picture(ctx, set(), lambda: True).metadata['credit'], expected)

    def test_no_permission_no_safe_topic_and_throttling(self):
        ctx = context(PHASE, 'lunar phases', '', 'The Moon looks different every night.')
        no_subject = context(None, 'my school address', '', 'There are lots of schools.')
        with patch.object(web, 'api', side_effect=web.Throttled) as api:
            self.assertIsNone(pictures.find_picture(ctx, set(), lambda: False))
            self.assertIsNone(pictures.find_picture(no_subject, set(), lambda: True))
            api.assert_not_called()
            self.assertIsNone(pictures.find_picture(ctx, set(), lambda: True))
            api.assert_called_once()
        names = ['Lunar phase one.png', 'Lunar phase two.png', 'Lunar phase three.png']
        rows = pages(*(commons(i, name) for i, name in enumerate(names, 1)))
        with patch.object(web, 'api', side_effect=[embedded(PHASE, *names), rows, rows]) as api, \
                patch.object(web, 'download', return_value=(raster(), 'image/jpeg')) as download:
            self.assertIsNone(pictures.find_picture(ctx, set(), lambda: True))
        self.assertEqual(download.call_count, 4)  # two per pool, even when the MIME is wrong
        self.assertEqual(api.call_count, 3)
        with patch.object(web, 'api', side_effect=[embedded(PHASE, *names), rows]) as api, \
                patch.object(web, 'download', side_effect=web.Throttled) as download:
            self.assertIsNone(pictures.find_picture(ctx, set(), lambda: True))
        self.assertEqual(api.call_count, 2)
        download.assert_called_once()

    def test_raster_decode_caps_size_rejects_bad_mime_animation_and_fingerprints(self):
        raw = raster(100, 100)
        large, fingerprint = pictures._decode(raster(2048, 1024), 'image/png')
        self.assertEqual((large.get_width(), large.get_height()), (640, 320))
        self.assertEqual(fingerprint, pictures._decode(raw, 'image/png')[1])
        self.assertNotEqual(fingerprint, pictures._decode(raster(color=0x207db4ff), 'image/png')[1])
        animated = raw[:33] + b'\0\0\0\0acTL\0\0\0\0' + raw[33:]
        for payload, mime in ((b'corrupt', 'image/png'), (raw, 'image/jpeg'), (raster(30, 30), 'image/png'),
                              (raw[:-10], 'image/png'), (animated, 'image/png')):
            with self.assertRaises(ValueError):
                pictures._decode(payload, mime)
