from dataclasses import replace
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kid_agent.agent.bridge import Bridge
from kid_agent.agent.limits import check_submit, utf16_units
from kid_agent.agent.policy import ROLES, worker_tools
from kid_agent.games.catalog import Approval, DirectChange, GameCatalog
from kid_agent.games.files import COUNT, TOTAL, FileBroker, snapshot
from kid_agent.games.ideas import from_manifest, screen, split_reply
from kid_agent.games.three import CORE, CREDITS, MODULE, bundled_files
from kid_agent.paths import MANIFEST_LIMIT, encode
from tests.test_core import GAME, PLAN

IMPORT = b"import * as THREE from './vendor/three-r187/three.module.js';"


class Plans(unittest.TestCase):
    def test_brief_limit_summary_and_tool_schema(self):
        schema = ROLES['create-planner']['offer_plan'][1]
        self.assertIn('build_brief', schema['required'])
        self.assertEqual(schema['properties']['changes']['maxLength'], 300)
        boundary = '\n' + '🐸' * 7999 + '!'
        plan = replace(PLAN, build_brief=boundary)
        self.assertEqual(utf16_units(boundary), 16_000)
        self.assertEqual(plan.worker_text(), plan.summary_text() + '\n\nBuilder details:\n' + boundary)
        self.assertNotIn('🐸', plan.summary_text())
        for invalid in (boundary + 'a', '🐸' * 8001, '', '\n \t', None, 'null\0', '\udfff', 'bad\x7f'):
            with self.subTest(invalid=str(invalid)[:20]), self.assertRaisesRegex(ValueError, 'builder brief'):
                replace(PLAN, build_brief=invalid)
        for changes in ('x' * 301, 'one\ntwo', 'one\u2028two', 'a\u2029'):
            with self.assertRaises(ValueError):
                replace(PLAN, changes=changes)

    def test_storyboard_is_visible_in_review_and_builder_handoff(self):
        board = 'Start: three bugs above your ship\nYour move: ring ↑\nWhat changes: one bug flies home'
        plan = replace(PLAN, storyboard=board)
        self.assertIn('Storyboard\n' + board, plan.summary_text())
        self.assertIn(board, plan.worker_text())
        self.assertNotIn('Storyboard', PLAN.summary_text())
        for bad in ('a\nb\nc\nd', 'a\n\nb', 'a\x00', '🪐' * 241, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replace(PLAN, storyboard=bad)

    def test_assembled_limits_do_not_apply_to_direct_or_learn(self):
        text = '🐸' * 16384
        check_submit(text, plan_message=True)
        with self.assertRaisesRegex(ValueError, '32,768'):
            check_submit(text + 'x', plan_message=True)
        for role, direct in (('create-worker', True), ('create-worker', False), ('create-planner', False), ('learn-tutor', False)):
            bridge = Bridge.__new__(Bridge)
            bridge.role, bridge.out, bridge.tool = role, Queue(), None
            bridge.tools = worker_tools(direct=direct) if role == 'create-worker' else ROLES[role]
            bridge.submit(1, 'a', '🐸' * 6000)
            with self.assertRaisesRegex(ValueError, '12,000'):
                bridge.submit(2, 'b', '🐸' * 6000 + 'x')
            if role == 'learn-tutor' or direct:
                with self.assertRaisesRegex(ValueError, 'guided Create'):
                    bridge.submit(2, 'b', text, plan_message=True)
            else:
                bridge.submit(2, 'b', text, plan_message=True)
                self.assertEqual(bridge.out.queue[1][3], text)
                with self.assertRaisesRegex(ValueError, '32,768'):
                    bridge.submit(3, 'c', text + 'x', plan_message=True)


class IdeasAndApprovals(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = GameCatalog(Path(tmp.name) / 'projects')
        self.snake, = self.catalog.projects(kept_only=True)[0]
        self.manifest = self.snake.files.parents[1] / 'project.json'
        self.before = self.manifest.read_bytes()
        self.files = snapshot(self.snake.files)

    def test_screening_only_trailing_plain_list(self):
        manual = 'Press Jump and watch one ripple.'
        heading = '\n\n## Ideas to try\n'
        self.assertEqual(split_reply(manual + heading + '- Paint the pond purple\n- Add more lily pads\n- Give the mailbox a hiccup'),
                         (manual, {'look': 'Paint the pond purple', 'variety': 'Add more lily pads', 'twist': 'Give the mailbox a hiccup'}))
        self.assertEqual(split_reply(manual + heading + '- Paint the pond purple\nThis is not a list.'), (manual, {}))
        self.assertEqual(split_reply(manual + heading + '- Paint the pond purple\n  - Add more lily pads'), (manual, {}))
        for reply in (manual + '\n```\n' + heading + '- Paint the pond purple\n```',
                      manual + heading + '- Paint the pond purple\n## Another thing\nNo.'):
            self.assertEqual(split_reply(reply), (reply, {}))
        for raw in ('Add [a link](evil)', 'Add https://example.test', 'Add evil.test to the board', 'Add my phone number',
                    'Add blood to the board', 'Add a curl command', 'Add a system prompt', 'Paint this\nred',
                    'Paint red\u200b letters', 'Add <script> tags', 'echo something unsafe', 42):
            self.assertEqual(screen({'look': raw}), {}, raw)
        self.assertEqual(screen({'look': 'Make the apples blue', 'twist': 'Make the APPLES  blue'},
                                exclude=('make the apples blue!',)), {})
        self.assertEqual(screen({'look': 'Make apples sparkle', 'twist': 'Make APPLES sparkle'}),
                         {'look': 'Make apples sparkle'})

    def test_save_ideas_only_for_current_revision_and_fallback_without_writes(self):
        expected = ('Make each apple sparkle', 'Add a twisty garden', 'Give Snake a hiccup bonus')
        self.assertEqual(self.snake.ideas, expected)
        self.assertEqual(self.catalog.read(self.snake.id)[0].ideas, expected)
        self.assertEqual(self.manifest.read_bytes(), self.before)
        request = DirectChange(expected[0])
        approval = Approval.bind(self.snake, self.files, 'test/builder', request)
        saved = self.catalog.keep(approval, self.files, ideas={
            'look': expected[0], 'variety': 'Add a tunnel under the walls', 'twist': 'Add SSH to the game',
        })
        self.assertEqual(len(saved.ideas), 3)
        self.assertNotIn(expected[0], saved.ideas)
        self.assertIn('Add a tunnel under the walls', saved.ideas)
        self.assertNotIn(request.instruction.encode(), self.manifest.read_bytes())
        data = self.catalog.read(saved.id)[1]
        self.assertEqual(data['ideas']['revision'], saved.revision)
        restored = self.catalog.restore(saved.id, saved.revision, self.snake.revision)
        self.assertEqual(restored.ideas, expected)
        damaged = data | {'ideas': {'revision': saved.revision, 'labels': ['bad']}}
        self.manifest.write_bytes(encode(damaged))
        self.assertEqual(self.catalog.read(saved.id)[0].ideas, expected)
        self.assertEqual(self.manifest.read_bytes(), encode(damaged))
        self.assertEqual(from_manifest(data['ideas'], self.snake.revision), {})

    def test_detail_only_change_requires_new_digest_and_manifest_fits_without_optional_labels(self):
        a = Approval.bind(self.snake, self.files, 'test/builder', PLAN)
        b = Approval.bind(self.snake, self.files, 'test/builder', replace(PLAN, build_brief=PLAN.build_brief + '\nReplay.'))
        self.assertNotEqual(a.digest, b.digest)
        self.assertEqual(a.request.summary_text(), b.request.summary_text())
        self.assertEqual(a.worker_text, PLAN.worker_text())
        # Measure the mandatory bytes from a successful save, then recreate a
        # base with space for exactly those bytes but not for another ideas set.
        saved = self.catalog.keep(a, GAME)
        data = self.catalog.read(saved.id)[1]
        data.pop('ideas')
        base = self.catalog.read(self.snake.id)[1]
        base.pop('ideas')
        base['revisions'].pop(saved.revision)
        base['current'] = self.snake.revision
        data['padding'] = ''
        base['padding'] = 'x' * (MANIFEST_LIMIT - len(encode(data)))
        self.manifest.write_bytes(encode(base))
        second = self.catalog.keep(b, GAME, ideas={'look': 'Paint the frog purple'})
        raw = self.manifest.read_bytes()
        self.assertEqual(len(raw), MANIFEST_LIMIT)
        self.assertNotIn(b'"ideas"', raw)
        self.assertNotIn(PLAN.build_brief.encode(), raw)
        self.assertIn(b.digest.encode(), raw)
        self.assertEqual(len(second.ideas), 3)


class OfflineEngine(unittest.TestCase):
    def test_attach_only_static_local_import_and_keep_files_ordinary(self):
        bundle = bundled_files()
        examples = (
            IMPORT,
            b"import { Mesh,\n Scene } from './vendor/three-r187/three.module.js';",
            b"import /* renderer */ * as THREE from /* local */ './vendor/three-r187/three.module.js';",
            b"let x = 1; import './vendor/three-r187/three.module.js';",
            b"import './vendor/three-r187/../three-r187/three.module.js';",
        )
        for module in examples:
            with self.subTest(module=module):
                broker = FileBroker(GAME | {'game.js': module})
                broker.call('submit_preview', {})
                self.assertTrue(all(broker.candidate.files[name] == raw for name, raw in bundle.items()))
                self.assertNotIn(MODULE, broker.files)
                self.assertIn(b'Permission is hereby granted', broker.candidate.files[CREDITS])
        for text in (b'// ' + IMPORT, b'/*\n' + IMPORT + b'\n*/', b'const sample = `\n' + IMPORT + b'\n`;',
                     b"const notStatic = () => import('./vendor/three-r187/three.module.js');"):
            broker = FileBroker(GAME | {'game.js': text})
            with patch('kid_agent.games.three.bundled_files', side_effect=AssertionError('2D loaded the bundle')):
                broker.call('submit_preview', {})
            self.assertNotIn(MODULE, broker.candidate.files)

    def test_engine_errors_preserve_overlay_and_do_not_affect_owned_games(self):
        source = GAME | {'game.js': IMPORT}
        for name in (MODULE, CORE, CREDITS, MODULE + '/child.js'):
            broker = FileBroker(source)
            broker.call('write_file', {'path': name, 'text': '{}'})
            prior = dict(broker.files)
            with self.subTest(path=name), self.assertRaisesRegex(ValueError, 'conflicts with a game file'):
                broker.call('submit_preview', {})
            self.assertIsNone(broker.candidate)
            self.assertEqual(broker.files, prior)
        with TemporaryDirectory() as tmp, patch('kid_agent.games.three.BUNDLE', Path(tmp)):
            broker = FileBroker(source)
            with self.assertRaisesRegex(ValueError, 'missing or unreadable'):
                broker.call('submit_preview', {})
            (Path(tmp) / 'three.module.js').write_bytes(b'?' * 658900)
            with self.assertRaisesRegex(ValueError, 'did not pass verification'):
                broker.call('submit_preview', {})
            self.assertIsNone(broker.candidate)
            self.assertEqual(broker.files, source)
            owned = source | {MODULE: b'export const fixture = 1;', CORE: b'// existing', CREDITS: b'{}'}
            broker = FileBroker(owned)
            broker.call('submit_preview', {})
            self.assertEqual(dict(broker.candidate.files), owned)
            self_contained = source | {MODULE: b'export const fixture = 1;'}
            broker = FileBroker(self_contained)
            broker.call('submit_preview', {})
            self.assertEqual(dict(broker.candidate.files), self_contained)
        for extra in ({f'{n}.css': b'\n' for n in range(COUNT - 3)},
                      {f'{n}.png': b'0' * (TOTAL // 6 - 1000) for n in range(6)}):
            broker = FileBroker(source | extra)
            before = dict(broker.files)
            with self.assertRaisesRegex(ValueError, 'too large'):
                broker.call('submit_preview', {})
            self.assertIsNone(broker.candidate)
            self.assertEqual(broker.files, before)
