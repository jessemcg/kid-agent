from dataclasses import replace
import json
from pathlib import Path
from queue import Queue
import socket
from threading import Event, Thread
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kid_agent.agent.bridge import Bridge
from kid_agent.agent.limits import check_submit, utf16_units
from kid_agent.agent.policy import ROLES, worker_tools
from kid_agent.games.catalog import Approval, DirectChange, GameCatalog, NothingChanged, PreviewChange, StaleBase
from kid_agent.games.history import card_fields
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


class ToolBridge(unittest.TestCase):
    def test_adapter_failure_does_not_break_next_call_or_stop(self):
        bridge = Bridge.__new__(Bridge)
        bridge.role, bridge.model = 'create-planner', 'fixture/model'
        bridge.run, bridge.token = 'run', 'token'
        bridge.tools, bridge.docs_tools = ROLES[bridge.role], ()
        bridge.variant = bridge.desktop = None
        bridge.dead, bridge.out = Event(), Queue()
        events, started, release = Queue(), Event(), Event()
        bridge.event = lambda *args: events.put(args)

        def handler(_, args):
            if args['first'] == 'bad':
                raise RuntimeError('private exception detail')
            if args['first'] == 'validation':
                raise ValueError('Choose two different ideas.')
            if args['first'] == 'interrupted':
                raise KeyboardInterrupt
            if args['first'] == 'slow':
                started.set()
                release.wait(5)
                return 'late result'
            return 'valid result'

        bridge.tool = handler
        bridge.tmp = TemporaryDirectory()
        address = str(Path(bridge.tmp.name) / 'bridge.sock')
        bridge.listener = socket.socket(socket.AF_UNIX)
        bridge.listener.bind(address)
        bridge.listener.listen(1)
        bridge.listener.settimeout(.2)
        worker = Thread(target=bridge._run, daemon=True)
        worker.start()
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(5)
            peer.connect(address)
            with peer.makefile('rb') as input_stream:
                receive = lambda: json.loads(input_stream.readline())

                def send(kind, turn=1, request='req', **fields):
                    peer.sendall(json.dumps(dict(v=1, role=bridge.role, run=bridge.run, token=bridge.token,
                                                 kind=kind, turn=turn, request=request, **fields)).encode() + b'\n')

                def call(name, first, **ids):
                    send('tool', name='offer_choices', args={'first': first, 'second': 'another'}, call=name, **ids)

                try:
                    names = sorted(bridge.tools)
                    send('ready', 0, '', model=bridge.model, tools=names, all=names, startup='startup')
                    self.assertEqual(events.get(timeout=5)[0], 'ready')
                    bridge.submit(1, 'req', 'A game')
                    self.assertEqual(receive()['kind'], 'submit')
                    send('busy')
                    self.assertEqual(events.get(timeout=5)[0], 'busy')
                    call('a', 'bad')
                    failure = receive()
                    self.assertEqual(failure['call'], 'a')
                    self.assertFalse(failure['ok'])
                    self.assertNotIn('private exception', failure['error'])
                    call('b', 'good')
                    self.assertEqual(receive()['value'], 'valid result')
                    call('validation', 'validation')
                    self.assertEqual(receive()['error'], 'Choose two different ideas.')
                    call('c', 'slow')
                    self.assertTrue(started.wait(5))
                    bridge.stop(1, 'req')
                    self.assertEqual(receive()['kind'], 'stop')
                    send('aborted')
                    self.assertEqual(events.get(timeout=5)[:3], ('aborted', 1, 'req'))
                    bridge.submit(2, 'next', 'Try another idea')
                    self.assertEqual(receive()['kind'], 'submit')
                    send('busy', 2, 'next')
                    self.assertEqual(events.get(timeout=5)[0], 'busy')
                    call('d', 'good', turn=2, request='next')
                    release.set()
                    self.assertEqual(receive()['call'], 'd')  # Cannot deliver the old call after Stop.
                    send('completed', 2, 'next', text='Done.')
                    self.assertEqual(events.get(timeout=5)[:3], ('completed', 2, 'next'))
                    bridge.submit(3, 'last', 'Try one more idea')
                    self.assertEqual(receive()['kind'], 'submit')
                    send('busy', 3, 'last')
                    self.assertEqual(events.get(timeout=5)[0], 'busy')
                    call('e', 'interrupted', turn=3, request='last')
                    self.assertEqual(events.get(timeout=5)[:3], ('unknown', 3, 'last'))
                    self.assertEqual(input_stream.readline(), b'')
                finally:
                    release.set()
                    bridge.close()
                    worker.join(3)


class IdeasAndApprovals(unittest.TestCase):
    def test_direct_instruction_accepts_only_plain_text_and_internal_lf(self):
        self.assertEqual(DirectChange(' \none\n\n two🌟\n ').worker_text(), 'one\n\n two🌟')
        longest = '🌟' * 3000 + '\n' + 'a' * 2999
        self.assertEqual(DirectChange(longest).worker_text(), longest)
        for value in ('', ' \n  ', longest + '!', 'one\ttwo', 'one\rtwo', 'one\x00two', 'one\x7ftwo', None):
            with self.subTest(value=repr(value)[:48]), self.assertRaises(ValueError):
                DirectChange(value)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = GameCatalog(Path(tmp.name) / 'projects')
        self.snake, = self.catalog.projects(kept_only=True)[0]
        self.manifest = self.snake.files.parents[1] / 'project.json'
        self.before = self.manifest.read_bytes()
        self.files = snapshot(self.snake.files)

    def test_preview_receipt_binds_attempt_but_checks_original_disk_base(self):
        def bind(request, model='test/builder'):
            return Approval.bind(self.snake, self.files, model, request)

        original = bind(replace(PLAN, build_brief='Private handoff'))
        worker = FileBroker(self.files)
        worker.call('submit_preview', {'commit_note': 'Changed the colors'})
        request = PreviewChange.follow(original, worker.candidate, 'Keep the colors')
        self.assertEqual(dict(request.preview_card)['controls'], PLAN.controls)
        self.assertNotIn('Private handoff', request.worker_text())
        self.assertNotIn('Changed the colors', request.worker_text())
        approval = bind(request)
        self.assertEqual(self.catalog.base(approval), self.files)
        self.assertNotEqual(approval.digest, bind(request, 'test/other').digest)
        for key in ('predecessor', 'preview_digest', 'previous', 'instruction'):
            self.assertNotEqual(approval.digest, bind(replace(request, **{key: 'different'})).digest)
        with self.assertRaises(NothingChanged):
            request.result(worker.candidate, approval.base_card)
        second = FileBroker(self.files, card=request.preview_card)
        second.call('submit_preview', {'controls': self.snake.controls, 'title': 'Red frog'})
        candidate = request.result(second.candidate, approval.base_card)
        self.assertEqual(candidate.card_changes, {'title': 'Red frog', 'goal': PLAN.goal})
        next_request = PreviewChange.follow(approval, candidate, 'Move slower')
        self.assertEqual(next_request.previous, 'Keep the colors')
        self.assertIs(next_request.original, original.request)
        self.assertEqual(dict(next_request.preview_card)['controls'], self.snake.controls)
        (self.snake.files / 'index.html').write_bytes(b'<main>External edit</main>')
        with self.assertRaises(StaleBase):
            self.catalog.base(bind(next_request))
        with self.assertRaises(StaleBase):
            self.catalog.keep(approval, candidate.files, proposed=candidate.card_changes)

    def test_feedback_excerpts_only_old_context(self):
        original = DirectChange('🌟' * 6000)
        approval = Approval.bind(self.snake, self.files, 'test/builder', original)
        broker = FileBroker(self.files, card=approval.card)
        broker.call('submit_preview', {})
        latest = '🐸' * 5000 + '\nKeep this ending'
        request = replace(PreviewChange.follow(approval, broker.candidate, latest), previous='A' * 6000)
        self.assertLessEqual(utf16_units(request.worker_text()), 12000)
        self.assertEqual(request.worker_text().count('[excerpt]'), 2)
        self.assertTrue(request.worker_text().endswith(latest))
        with self.assertRaisesRegex(ValueError, 'shorten'):
            replace(request, instruction='🐸' * 6000).worker_text()
        with self.assertRaises(ValueError):
            replace(request, instruction='bad\ttext')

    def test_preview_card_and_plan_reject_invalid_lines_before_freezing(self):
        card = {key: getattr(self.snake, key) for key in ('title', 'goal', 'controls')}
        approval = Approval.bind(self.snake, self.files, 'test/builder', DirectChange('Rename the game'))
        broker = FileBroker(self.files, card=card)
        for field in card:
            for ending in ('\x00', '\t', '\x7f', '\x85', '\u2028', '\u2029', '\udfff'):
                with self.subTest(field=field, ending=repr(ending)):
                    with self.assertRaisesRegex(ValueError, f'Invalid {field}'):
                        broker.call('submit_preview', {field: 'Renamed' + ending})
                    self.assertIsNone(broker.candidate)
                    with self.assertRaisesRegex(ValueError, f'Invalid {field}'):
                        replace(PLAN, **{field: 'Renamed' + ending})
                    with self.assertRaisesRegex(ValueError, 'history is missing or damaged'):
                        card_fields(card | {field: 'Renamed' + ending})
        title = 'L’été des grenouilles 🐸'
        broker.call('submit_preview', {'title': title})
        saved = self.catalog.keep(approval, broker.candidate.files, proposed=broker.candidate.card_changes,
                                  message='Renamed the game')
        self.assertEqual(saved.title, title)
        self.assertEqual(dict(self.catalog.versions(saved.id, saved.revision).card)['title'], title)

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
        saved = self.catalog.keep(approval, {**self.files, 'index.html': self.files['index.html'] + b'<!-- sparkle -->'},
                                  message='Made apples sparkle', ideas={
            'look': expected[0], 'variety': 'Add a tunnel under the walls', 'twist': 'Add SSH to the game',
        })
        self.assertEqual(len(saved.ideas), 3)
        self.assertNotIn(expected[0], saved.ideas)
        self.assertIn('Add a tunnel under the walls', saved.ideas)
        self.assertNotIn(request.instruction.encode(), self.manifest.read_bytes())
        data = self.catalog.read(saved.id)[1]
        self.assertEqual(data['ideas']['revision'], saved.revision)
        view = self.catalog.versions(saved.id, saved.revision)
        restored, _ = self.catalog.restore(saved.id, saved.revision, 1, receipt=view.receipt)
        self.assertEqual(restored.ideas, expected)
        damaged = self.catalog.read(saved.id)[1] | {'ideas': {'revision': restored.revision, 'labels': ['bad']}}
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
        # Leave space for a revision row and the history marker, but not for optional ideas.
        base = json.loads(self.before)
        data = base | {'git_history': True, 'current': 'a' * 32, 'padding': '', 'revisions': {
            **base['revisions'], 'a' * 32: {'title': PLAN.title, 'goal': PLAN.goal, 'controls': PLAN.controls,
                                           'kept': True, 'parent': self.snake.revision, 'playtest': 'manual',
                                           'approved_plan': b.digest}}}
        base['padding'] = 'x' * (MANIFEST_LIMIT - len(encode(data)))
        self.manifest.write_bytes(encode(base))
        second = self.catalog.keep(b, GAME, message='Changed the game', ideas={'look': 'Paint the frog purple'})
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
