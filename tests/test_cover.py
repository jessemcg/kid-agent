from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from kid_agent.games import cover
from kid_agent.games.catalog import Approval, DirectChange, GameCatalog
from kid_agent.games.files import FileBroker, snapshot
from tests.test_core import GAME, PLAN

FOX = '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 240">
<defs><linearGradient id="sky"><stop stop-color="#272b62"/><stop offset="1" stop-color="#514278"/></linearGradient></defs>
<rect width="320" height="240" fill="url(#sky)"/><g fill="#ff9338"><path d="M65 65 L120 93 Q160 74 200 93 L255 65 L232 150 Q208 190 160 209 Q110 189 85 150 Z"/></g>
<circle cx="132" cy="131" r="8"/><circle cx="188" cy="131" r="8"/></svg>'''


class CoverTests(unittest.TestCase):
    def test_first_build_save_edit_and_replace(self):
        with TemporaryDirectory() as root:
            catalog = GameCatalog(Path(root) / 'projects')
            game = catalog.create()
            base = snapshot(game.files)
            build = FileBroker(base, first_build=True)
            with self.assertRaisesRegex(ValueError, 'set_cover'):
                build.call('submit_preview', {})
            build.call('set_cover', {'svg': FOX})
            build.call('submit_preview', {})
            saved = catalog.keep(Approval.bind(game, base, 'test/builder', PLAN), build.candidate.files)
            files = snapshot(saved.files)
            png = files[cover.PATH]
            self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertNotIn(cover.PATH, snapshot(game.files))
            edit = FileBroker(files)
            edit.call('write_file', {'path': 'style.css', 'text': 'body {color: blue}'})
            edit.call('submit_preview', {})
            self.assertEqual(edit.candidate.files[cover.PATH], png)
            request = DirectChange('Make my fox cover blue')
            approval = Approval.bind(saved, files, 'test/builder', request)
            edit = FileBroker(files, card=approval.card)
            edit.call('set_cover', {'svg': FOX.replace('#ff9338', '#3388ff')})
            edit.call('submit_preview', {})
            changed = catalog.keep(approval, edit.candidate.files, message='Updated the cover art')
            self.assertNotEqual(snapshot(changed.files)[cover.PATH], png)
            self.assertEqual(snapshot(saved.files), files)

    def test_failed_art_never_blocks_game_or_replaces_cover(self):
        for original in (GAME, GAME | {cover.PATH: b'old cover'}):
            build = FileBroker(original, first_build=True)
            for svg in ('not xml', '<svg/>', '<svg><image href="x"/></svg>', '<svg><style/></svg>',
                        '<svg><rect fill="url(https://example.test)"/></svg>',
                        '<!DOCTYPE svg><svg/>', '<svg>' + '<g/>' * 256 + '</svg>'):
                with self.subTest(svg=svg[:40]), self.assertRaises(ValueError):
                    build.call('set_cover', {'svg': svg})
            build.call('submit_preview', {})
            self.assertEqual(build.candidate.files, original)
