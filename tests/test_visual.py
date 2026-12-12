"""Visual frame, opt-in installer, reviewed renderer and real Pi loopback checks."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import pty
from queue import Queue
import select
from shlex import quote
import shutil
import subprocess
import sys
import venv
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4
import unittest
from unittest.mock import patch

from kid_agent.agent.bridge import Bridge
from kid_agent.agent.openui import PACKAGE_DIR, offer_install, package_files, probe, stage, terminal_offer
from kid_agent.agent.pi import trusted_agent
from kid_agent.agent.policy import ROLES
from kid_agent.learn.visual import Viewer, decode_frame, viewer_ready
from tests.local_provider import MODEL, provider

QUESTION = '!Do the seedlings always grow this fast? @draft'
BODY = 'Seedling height\n\nThe heights on days 1, 2 and 3 were 2, 4 and 7 cm. This is one plant, not a rule.'
CHART = ('BarChart(["Day 1","Day 2","Day 3"],[2,4,7],"Seedling height","cm",'
         '[Tooltip("Day 3","Tap for detail","The seedling was 7 cm tall on day 3.")])')
CHART_VIEW = ('root = Tabs([TabItem("Heights",[' + CHART + ',Text("One plant, not a rule.")]),'
              'TabItem("Compare",[Faq([FaqItem("Which gap had more growth?","Day 2 to day 3. This is one plant, not a rule.")],false)])])')
PROCESS = ('root = Stack([Dag([DagNode("a","Cool air"),DagNode("b","Tiny droplets")],[["a","b"]],"TB","How fog forms"),'
           'Faq([FaqItem("Why droplets?","Water vapor condenses as the air cools.")],false)])')
MOON = ('root = Stack([Text("Sunlight or shadow?","heading"),Faq([FaqItem("Is a crescent Earth’s shadow?",'
        '"No. We see only part of the Moon’s sunlit half.")],false)])')
MOON_BODY = 'A crescent is just part of the Moon’s sunlit half. Earth’s shadow causes lunar eclipses, not ordinary Moon phases.'
FAKE_MOON = 'root = Stack([BarChart(["Crescent","Full"],[0.3,1],"Moon"),Faq([FaqItem("What changes?","The lit part we see.")])])'
PAN = ('root = Stack([Graph([GraphNode("a","Long left node"),GraphNode("b","Long middle node"),GraphNode("c","Long right node")],'
       '[GraphEdge("a","b","first step"),GraphEdge("b","c","next step")],"LR","A process"),Faq([FaqItem("What next?","Follow the arrows.")])])')


def frame_text(frame):
    return '\n'.join(''.join(text for _, text in row) for row in frame.rows)


def frame_words(frame):
    return ' '.join(frame_text(frame).replace('│', ' ').split())


def installed(case):
    package = Path(os.environ.get('KID_TEST_OPENUI_PATH', trusted_agent() / PACKAGE_DIR))
    source = package.parents[2] if package.name == 'pi-openui' and package.parent.name == 'node_modules' else None
    if not source or not probe(source).ready:
        case.skipTest('requires the reviewed pi-openui 0.5.0 in a Pi profile; optionally set KID_TEST_OPENUI_PATH')
    return package


def add_package(source, package):
    (source / PACKAGE_DIR).parent.mkdir(parents=True, exist_ok=True)
    (source / PACKAGE_DIR).symlink_to(package)


class OptionalSetup(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.profile = self.root / 'normal-pi'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.real_node = shutil.which('node')
        self.calls = self.root / 'calls'
        self.pi = self.bin / 'pi'
        self.pi.write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo 1.9.1; exit; fi\n'
                           'printf "%s\\n" "$PI_CODING_AGENT_DIR" "$@" >> "$KA_INSTALL_CALLS"\nexit "${KA_INSTALL_STATUS:-0}"\n')
        self.pi.chmod(0o700)
        node = self.bin / 'node'
        node.write_text('#!/bin/sh\necho v22.23.1\n')
        node.chmod(0o700)
        self.enterContext(patch.dict(os.environ, HOME=str(self.root), PATH=str(self.bin),
                                     PI_CODING_AGENT_DIR=str(self.profile), KA_INSTALL_CALLS=str(self.calls)))

    def offer(self, answer):
        class Tty:
            value = ''

            def readline(self): return answer
            def write(self, value): self.value += value
            def flush(self): pass

        tty = Tty()
        offer_install(tty, tty)
        return tty.value

    def test_installer_offer_uses_a_nonseekable_terminal(self):
        master, slave = pty.openpty()
        try:
            os.write(master, b'yes\n')
            terminal_offer(os.ttyname(slave))
            self.assertIn(b'Install pi-openui', os.read(master, 4096))
            self.assertEqual(self.calls.read_text().splitlines(),
                             [str(self.profile), 'install', 'npm:pi-openui@0.5.0'])
        finally:
            os.close(slave)
            os.close(master)

    def test_absent_decline_yes_and_failed(self):
        self.assertEqual(probe().state, 'absent')
        self.assertIn('Install pi-openui for visual answers? [y/N]', self.offer('\n'))
        self.assertIn('normal Pi profile', self.offer('No\n'))
        self.assertFalse(self.calls.exists())
        self.offer('YES\n')
        args = [str(self.profile), 'install', 'npm:pi-openui@0.5.0']
        self.assertEqual(self.calls.read_text().splitlines(), args)
        with patch.dict(os.environ, KA_INSTALL_STATUS='42'):
            self.assertIn('Kid Agent is installed', self.offer('y\n'))
        self.assertEqual(self.calls.read_text().splitlines(), args * 2)

    def test_incompatible_and_missing_pi_never_install(self):
        directory = self.profile / PACKAGE_DIR
        directory.mkdir(parents=True)
        (directory / 'package.json').write_text('{"version":"0.6.0"}')
        self.assertEqual(probe().state, 'incompatible')
        self.assertIn('left alone', self.offer('y\n'))
        self.pi.unlink()
        self.assertEqual(probe().state, 'no-pi')
        self.assertNotIn('Install', self.offer('y\n'))
        self.assertFalse(self.calls.exists())

    def test_present_reuses_reviewed_package(self):
        # The fixture executable stands in for Pi even for the installed option.
        package = Path(os.environ.get('KID_TEST_OPENUI_PATH', self.profile / PACKAGE_DIR))
        if not package.is_dir():
            self.skipTest('set KID_TEST_OPENUI_PATH to use the installed reviewed package')
        add_package(self.profile, package)
        # A current-looking --version with no working viewer must not pass.
        self.assertEqual(probe().state, 'viewer-failed')
        self.assertIn('could not draw', self.offer('yes\n'))
        if not self.real_node:
            self.skipTest('requires Node to verify the working viewer')
        (self.bin / 'node').unlink()
        (self.bin / 'node').symlink_to(self.real_node)
        self.assertEqual(probe().state, 'ready')
        self.assertIn('already installed', self.offer('yes\n'))
        self.assertFalse(self.calls.exists())


class ReleaseWorker(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'requires Node')
    def test_packaged_viewer_draws_without_a_typescript_entry_or_pi_profile(self):
        with TemporaryDirectory() as folder:
            node = Path(folder) / 'js-only-node'
            node.write_text('#!/bin/sh\nfor last do :; done\ncase "$last" in *.mjs) ;; *) exit 1;; esac\n'
                            'exec ' + quote(shutil.which('node')) + ' "$@"\n')
            node.chmod(0o700)
            self.assertTrue(viewer_ready(str(node)))

    def test_worker_starts_without_kid_agent_in_site_packages(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            venv.EnvBuilder(with_pip=False).create(root / 'runtime')
            python = str(root / 'runtime/bin/python')
            snapshot = root / 'visual snapshot'
            snapshot.mkdir()
            # The release installer uses --no-install-project. Prove the old
            # module lookup fails before exercising the actual worker launch.
            check = subprocess.run([python, '-I', '-c',
                                    'import importlib.util,sys; sys.exit(importlib.util.find_spec("kid_agent") is not None)'],
                                   cwd=snapshot)
            self.assertEqual(check.returncode, 0)
            renderer = root / 'fixture-node'
            renderer.write_text('#!/bin/sh\nread -r request\n'
                                'echo \'{"v":1,"id":1,"width":30,"rows":[[["","Ready"]]],"hits":[]}\'\n')
            renderer.chmod(0o700)
            with patch.object(sys, 'executable', python):
                viewer = Viewer(snapshot, str(renderer), lambda: True)
            try:
                self.assertEqual(frame_text(viewer.request('load')), 'Ready')
            finally:
                viewer.close()


class FramePolicy(unittest.TestCase):
    def test_terminal_controls_and_stale_frames_never_decode(self):
        doc = dict(v=1, id=1, width=30, rows=[[['aB', 'Visible']]], hits=[])
        self.assertEqual(frame_text(decode_frame(json.dumps(doc), 1)), 'Visible')
        with self.assertRaises(ValueError):
            decode_frame(json.dumps(doc), 2)
        for text in ('\x1b]52;c;test\a', '\r\n', '\u009b2J', '\u202e', '\ud800'):
            with self.subTest(text=repr(text)), self.assertRaises(ValueError):
                decode_frame(json.dumps({**doc, 'rows': [[['a', text]]]}), 1)
        with self.assertRaises(ValueError):
            decode_frame(json.dumps({**doc, 'rows': [[['\x1b[4m', 'Run']]]}), 1)


class OfflineVisual(unittest.TestCase):
    def setUp(self):
        self.package = installed(self)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / 'fixture'
        add_package(self.source, self.package)
        self.node = probe(self.source).node
        self.snapshot = self.root / 'staged'
        stage(self.snapshot, self.source)

    @contextmanager
    def viewer(self):
        viewer = Viewer(self.snapshot, self.node, lambda: True)
        try:
            yield viewer
        finally:
            viewer.close()

    def test_chart_process_and_comparison_reveal_at_both_widths(self):
        for width in (20, 30, 78):
            with self.subTest(width=width), self.viewer() as view:
                frame = view.request('load', body=BODY, source=CHART_VIEW, lang=1, width=width)
                visible = frame_words(frame)
                for value in ('2cm', '4cm', '7cm', 'Day 3', 'not a rule.'):
                    self.assertIn(value, visible)
                hit = next(t for t in frame.hits if t.kind == 'tip')
                detail = view.request('activate', **{'from': frame.serial, 'target': hit.id, 'key': None})
                self.assertIn('tall on day 3.', frame_words(detail))
                tab = next(t for t in detail.hits if t.label == 'Compare')
                comparison = view.request('activate', **{'from': detail.serial, 'target': tab.id, 'key': None})
                faq = next(t for t in comparison.hits if t.kind == 'faq')
                self.assertFalse(faq.active)
                opened = view.request('activate', **{'from': comparison.serial, 'target': faq.id, 'key': None})
                self.assertIn('Day 2 to day 3.', frame_words(opened))
                resized = view.request('resize', width=78 if width == 30 else 30)
                self.assertTrue(next(t for t in resized.hits if t.id == faq.id).active)
            for source, label, body in ((PROCESS, 'condenses', 'Water condenses as air cools.'), (MOON, 'sunlit half', MOON_BODY)):
                with self.subTest(width=width, label=label), self.viewer() as view:
                    frame = view.request('load', body=body, source=source, lang=1, width=width)
                    faq = next(t for t in frame.hits if t.kind == 'faq')
                    self.assertFalse(faq.active)
                    opened = view.request('activate', **{'from': frame.serial, 'target': faq.id, 'key': None})
                    self.assertIn(label, frame_words(opened))

    def test_wide_graph_pan_buttons(self):
        with self.viewer() as view:
            first = view.request('load', body='Follow the arrows.', source=PAN, lang=1, width=24)
            right = [t for t in first.hits if t.kind == 'pan'][-1]
            next_frame = view.request('activate', **{'from': first.serial, 'target': right.id, 'key': 'right'})
            self.assertNotEqual(frame_text(first), frame_text(next_frame))

    def test_viewer_refuses_unsafe_source_before_layout(self):
        unsafe = [FAKE_MOON, 'root = Stack([Text("oops")', 'root = Stack([Button("Click")])',
                  'root = Stack([Choice("Send?",["Yes","No"])])', 'root = Stack([CodeBlock("cp")])',
                  'root = Stack([Image("data:image/png;base64,AA")])',
                  'root = Stack([Faq([FaqItem("Tap","![surprise](/tmp/do-not-open)")])])',
                  'root = Stack([Faq([FaqItem("Tap","[surprise](https://example.invalid)")])])',
                  'root = Stack([Metric("Label","Value",null,null,[Tooltip("Label","hint","detail","code")])])',
                  'root = Stack([Text("\\u001B[2J")])', 'root = Stack([Text("Nothing to tap")])',
                  MOON + '\nunused = Image("/tmp/do-not-open")', ' ' * 16001 + MOON]
        for source in unsafe:
            with self.subTest(source=source[:60]), self.viewer() as view, self.assertRaises(ConnectionError):
                view.request('load', body=MOON_BODY, source=source, lang=1, width=30)

    def test_artifact_snapshot_has_only_manifest_files_and_adapters(self):
        expected = {name for name, _ in package_files(self.source)} | {'visual-policy.ts'}
        self.assertEqual({str(p.relative_to(self.snapshot)) for p in self.snapshot.rglob('*') if p.is_file()}, expected)


@unittest.skipUnless(os.environ.get('KID_TEST_PI') == '1', 'set KID_TEST_PI=1 for real Pi loopback')
class VisualPi(unittest.TestCase):
    def setUp(self):
        self.package = installed(self)

    @contextmanager
    def tutor(self, source, tool=None):
        add_package(source, self.package)
        events = Queue()
        bridge = Bridge('learn-tutor', MODEL, 11, tool, lambda *item: events.put(item), source=source, thinking='medium')

        def take(timeout=15):
            until = monotonic() + timeout
            while (left := until - monotonic()) > 0:
                event = events.get(timeout=left)
                if event[0] != 'busy':
                    return event
            self.fail('Tutor bridge did not settle')

        process = reader = None
        master, slave = pty.openpty()
        try:
            try:
                process = subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm-256color'},
                                           stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            finally:
                os.close(slave)

            def drain():
                try:
                    while process.poll() is None:
                        if select.select([master], [], [], .1)[0] and not os.read(master, 65536):
                            break
                except OSError:
                    pass

            reader = Thread(target=drain, daemon=True)
            reader.start()
            self.assertEqual(take(), ('ready', 0, '', None))
            request = uuid4().hex
            bridge.submit(1, request, QUESTION)
            event = take()
            self.assertEqual(event[:3], ('completed', 1, request), event)
            yield bridge, take
        finally:
            bridge.close()
            if process:
                process.kill()
                process.wait()
            if reader:
                reader.join(2)
            os.close(master)
            bridge.thread.join(2)

    def visual(self, bridge, take, *, body=BODY, authorize=lambda: True):
        request = uuid4().hex
        bridge.submit_visual(2, request, 1, body, authorize=authorize)
        kind, turn, received, result = take()
        self.assertEqual((turn, received), (2, request))
        return kind, result

    def test_reference_invalid_then_success_and_duplicate_are_bound(self):
        bad = 'root = Stack([Faq([FaqItem("Tap","![picture](/tmp/do-not-open)")])])'
        with provider(lambda _, n: (BODY if n == 1 else 'Ready.', {2: [('render_widget', {'reference': True})],
                3: [('render_widget', {'source': bad})], 4: [('render_widget', {'source': CHART_VIEW})],
                5: [('render_widget', {'source': PROCESS})]}.get(n, [])), reasoning=True) as (source, requests):
            with self.tutor(source) as (bridge, take):
                self.assertEqual(self.visual(bridge, take), ('visual_completed', {'source': CHART_VIEW, 'lang': 1}))
                self.assertEqual(len(requests), 6)
                for req in requests[1:]:
                    self.assertEqual([t['function']['name'] for t in req['tools']], ['render_widget'])
                    self.assertIn(req.get('reasoning_effort'), (None, 'off', 'none'))
                messages = requests[1]['messages']
                self.assertIn(QUESTION, str(messages))
                self.assertEqual([m['content'] for m in messages if m['role'] == 'assistant'], [BODY])
                self.assertIn('around 11 years old', messages[0]['content'])
                self.assertIn('using pi-openui', str(messages[-1]))
                self.assertNotIn(BODY, str(messages[-1]))
                self.assertIn('DagNode', requests[2]['messages'][-1]['content'])
                self.assertIn('plain text', requests[3]['messages'][-1]['content'])
                self.assertIn('first visual', requests[5]['messages'][-1]['content'])
                bridge.submit(3, uuid4().hex, 'What about next week?')
                self.assertEqual(take()[0], 'completed')
                followup = requests[-1]
                history = [m for m in followup['messages'] if m['role'] != 'system']
                self.assertNotIn('render_widget', str(history))
                self.assertNotIn('using pi-openui', str(history))
                self.assertIn(QUESTION, str(history))
                self.assertEqual([m['content'] for m in history if m['role'] == 'assistant'], [BODY])
                self.assertEqual(followup.get('reasoning_effort'), requests[0].get('reasoning_effort'))
                self.assertEqual({t['function']['name'] for t in followup['tools']}, set(ROLES['learn-tutor']))

    def test_visual_reuses_existing_evidence_without_calling_the_broker(self):
        searches = []
        def search(name, args):
            searches.append((name, args))
            return {'extract': 'Earlier evidence from the fixture.'}

        lookup = ('search_topic', {'query': 'seedling'})
        def reply(_, n):
            if n in (1, 3):
                return '', [lookup]  # a lookup is allowed for the answer, not the visual
            if n == 4:
                return '', [('render_widget', {'source': CHART_VIEW})]
            return BODY if n == 2 else 'Done.', []

        with provider(reply) as (source, requests), self.tutor(source, search) as (bridge, take):
            self.assertEqual(self.visual(bridge, take), ('visual_completed', {'source': CHART_VIEW, 'lang': 1}))
            self.assertEqual(searches, [lookup])
            self.assertIn('Earlier evidence from the fixture.', str(requests[2]['messages']))
            self.assertEqual({t['function']['name'] for t in requests[2]['tools']}, {'render_widget'})

    def test_false_success_round_limit_and_draw_limit(self):
        for expected, calls in [(1, lambda _: []),
                                (6, lambda _: [('render_widget', {'reference': True})]),
                                (3, lambda _: [('render_widget', {'source': 'bad'})])]:
            def reply(_, n):
                return (BODY, []) if n == 1 else ('Ready, I drew one!', calls(n))
            with self.subTest(expected=expected), provider(reply) as (source, requests), self.tutor(source) as (bridge, take):
                self.assertEqual(self.visual(bridge, take), ('failed', None))
                self.assertEqual(len(requests), expected + 1)
                self.assertFalse(bridge.dead.is_set())

    def test_fabricated_moon_series_is_blocked_then_plain_prose_becomes_visual(self):
        body = MOON_BODY + ' At full Moon we see 1 lit half.'
        with provider(lambda _, n: (body if n == 1 else 'Ready.', {2: [('render_widget', {'source': FAKE_MOON})],
                3: [('render_widget', {'source': MOON})]}.get(n, []))) as (source, requests):
            with self.tutor(source) as (bridge, take):
                self.assertEqual(self.visual(bridge, take, body=body), ('visual_completed', {'source': MOON, 'lang': 1}))
                self.assertIn('explicitly written', requests[2]['messages'][-1]['content'])

    def test_limits_and_recheck_before_dispatch(self):
        with provider(lambda *_: (BODY, [])) as (source, requests), self.tutor(source) as (bridge, take):
            with self.assertRaises(ValueError):
                bridge.submit_visual(2, uuid4().hex, 1, '😀' * 16001, authorize=lambda: True)
            self.assertEqual(self.visual(bridge, take, authorize=lambda: False), ('visual_skipped', None))
            self.assertEqual(len(requests), 1)
            bridge.submit(2, uuid4().hex, 'A real follow-up')
            self.assertEqual(take()[0], 'completed')

    def test_cancel_does_not_retry_or_close_tutor(self):
        def reply(_, n):
            if n == 2:
                sleep(1.5)
            return BODY, []

        with provider(reply) as (source, requests), self.tutor(source) as (bridge, take):
            request = uuid4().hex
            bridge.submit_visual(2, request, 1, BODY, authorize=lambda: True)
            until = monotonic() + 10
            while len(requests) == 1 and monotonic() < until:
                sleep(.02)
            self.assertEqual(len(requests), 2)
            bridge.stop(2, request)
            self.assertEqual(take()[:3], ('aborted', 2, request))
            bridge.submit(3, uuid4().hex, 'A real follow-up')
            self.assertEqual(take()[0], 'completed')
            self.assertEqual(len(requests), 3)
            self.assertNotIn('using pi-openui', str(requests[-1]))
