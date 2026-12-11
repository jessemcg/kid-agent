import os
import pty
import queue
import shutil
import subprocess
import threading
import unittest
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from kid_agent.agent.bridge import Bridge
from kid_agent.agent.pi import trusted_agent
from kid_agent.agent.policy import ROLES
from kid_agent.learn.starters import generate
from kid_agent.learn.turn import Evidence
from tests.wiki_fixtures import ECLIPSE, PHASE
from tests.local_provider import MODEL, provider


@unittest.skipUnless(os.environ.get('KID_TEST_PI') == '1' and shutil.which('pi'), 'set KID_TEST_PI=1 to test installed Pi with a loopback fixture')
class PiLive(unittest.TestCase):
    def test_interactive_literal_followup_and_only_role_tools(self):
        def reply(body, turn):
            tail = body['messages'][-1]
            if not body.get('tools'):
                return '["How does fog form?", "How do geckos climb?", "Why do shadows change?"]', []
            if tail['role'] == 'tool':
                return '# The Moon\nLight reaches one side at a time. What happens next?', []
            if turn == 2:
                return '', [('search_topic', {'query': 'lunar phases'}),
                            ('search_topic', {'query': 'lunar eclipse', 'visual_focus': 'Earth shadow'})]
            return '**Moonlight** is reflected sunlight.', []

        events = queue.Queue()
        tool_calls = []
        evidence = Evidence(lambda: True, 'Synthetic comparison', lambda q, **_: PHASE if q == 'lunar phases' else ECLIPSE)
        def tool(name, args):
            tool_calls.append((name, args))
            return evidence.call(name, args)
        with provider(reply, reasoning=True) as (source, requests):
            themes = ('clouds and weather', 'animal adaptations', 'light and color')
            choices = generate(MODEL, 10, themes, ('Never include this old question?',), threading.Event(),
                               lambda: True, source=source)
            self.assertEqual(len(choices), 3)
            self.assertEqual(len(requests), 1)
            starter = requests[0]
            self.assertFalse(starter.get('tools'))
            self.assertIn(starter.get('reasoning_effort'), (None, 'off', 'none'))
            self.assertEqual(starter['messages'][-1]['content'], [{'type': 'text', 'text': 'Themes: ' + '; '.join(themes)}])
            self.assertNotIn('Never include', str(starter['messages']))
            bridge = Bridge('learn-tutor', MODEL, 10, tool, lambda *args: events.put(args), source=source, thinking='medium')
            master, slave = pty.openpty()
            p = subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm-256color'},
                                 stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            os.close(slave)
            output = bytearray()
            def drain():
                try:
                    while raw := os.read(master, 32768):
                        output.extend(raw)
                        if len(output) > 65536:
                            del output[:-65536]
                except OSError:
                    pass
            t = threading.Thread(target=drain, daemon=True)
            t.start()
            try:
                self.assertEqual(events.get(timeout=24)[0], 'ready', output.decode(errors='replace'))
                first = uuid4().hex
                value = '!printf NOT_A_SHELL_COMMAND'
                bridge.submit(1, first, value)
                self.assertEqual(events.get(timeout=15)[:3], ('busy', 1, first))
                end = events.get(timeout=22)
                self.assertEqual(end[:3], ('completed', 1, first), (end, output.decode(errors='replace')))
                self.assertIn('The Moon', end[3])
                self.assertIn(b'Extensions', output)
                self.assertIn(b'bridge', output)
                self.assertEqual(tool_calls, [('search_topic', {'query': 'lunar phases'}),
                                              ('search_topic', {'query': 'lunar eclipse', 'visual_focus': 'Earth shadow'})])
                provided = [str(m['content']) for m in requests[2]['messages'] if m['role'] == 'tool']
                self.assertEqual(len(provided), 2)
                for text, article in zip(provided, (PHASE, ECLIPSE), strict=True):
                    self.assertIn(article.excerpt, text)
                    self.assertIn(article.url, text)
                self.assertEqual([s['url'] for s in evidence.sources], [PHASE.url, ECLIPSE.url])
                self.assertEqual(requests[1].get('reasoning_effort'), 'medium')
                instructions = requests[1]['messages'][0]['content']
                self.assertIn('Skip decorative emojis in the body, including paragraphs and lists.', instructions)
                self.assertIn('at most one emoji in the whole answer, beside the words of a relevant section heading', instructions)
                self.assertIn('contain no emojis, links, commands, formatting', instructions)
                names = sorted(t['function']['name'] for t in requests[1]['tools'])
                self.assertEqual(names, sorted(ROLES['learn-tutor']))
                self.assertEqual(requests[1]['messages'][-1]['content'], [{'type': 'text', 'text': value}])
                second = uuid4().hex
                bridge.submit(2, second, '/reset @not-a-file')
                self.assertEqual(events.get(timeout=15)[:3], ('busy', 2, second))
                self.assertEqual(events.get(timeout=20)[:3], ('completed', 2, second))
                self.assertEqual(requests[-1]['messages'][-1]['content'], [{'type': 'text', 'text': '/reset @not-a-file'}])
                self.assertEqual(requests[-1]['reasoning_effort'], 'medium')
                self.assertIn(value, str(requests[-1]['messages']))
                self.assertNotIn('Themes:', str(requests[-1]['messages']))
                self.assertEqual(len(requests), 4)  # both tool results reached the same follow-on request
            finally:
                bridge.close()
                p.kill()
                p.wait(timeout=5)
                t.join(1)
                os.close(master)

    def test_create_roles_can_complete_after_hours(self):
        for role in ('create-planner', 'create-worker'):
            with self.subTest(role=role):
                self.check_role_turn(role)

    def test_installed_context7_tool_visibility(self):
        package = trusted_agent() / 'npm/node_modules/@upstash/context7-pi'
        if not package.is_dir():
            self.skipTest('Context7 is not installed')
        for role, variant in [('create-planner', None), ('create-worker', None), ('create-worker', 'import'),
                              ('learn-tutor', None)]:
            with self.subTest(role=role, variant=variant):
                self.check_role_turn(role, package=package, variant=variant)

    def check_role_turn(self, role, *, package=None, variant=None):
        # Advance only the bridge clock, and only after Pi acknowledges the turn.
        offset = 0
        events = queue.Queue()
        def event(*args):
            nonlocal offset
            if args[0] == 'busy' and role.startswith('create-'):
                offset = 86400
            events.put(args)

        with provider(lambda *_: ('A game plan.', [])) as (source, requests), patch('kid_agent.agent.bridge.time') as clock:
            clock.monotonic.side_effect = lambda: monotonic() + offset
            if package:
                target = source / 'npm/node_modules/@upstash/context7-pi'
                target.parent.mkdir(parents=True)
                target.symlink_to(package)
            bridge = Bridge(role, MODEL, 10, None, event, source=source, variant=variant)
            master, slave = pty.openpty()
            try:
                with subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm'},
                                      stdin=slave, stdout=slave, stderr=slave, start_new_session=True) as process:
                    try:
                        self.assertEqual(events.get(timeout=24)[0], 'ready')
                        request = uuid4().hex
                        bridge.submit(1, request, 'Plan a space game.')
                        self.assertEqual(events.get(timeout=12)[0], 'busy')
                        self.assertEqual(events.get(timeout=15)[:3], ('completed', 1, request))
                        self.assertEqual(len(requests), 1)
                        docs = {'resolve-library-id', 'query-docs'}
                        names = {t['function']['name'] for t in requests[0]['tools']}
                        self.assertEqual(names & docs, docs if package and role.startswith('create-') else set())
                    finally:
                        process.kill()
            finally:
                bridge.close()
                os.close(slave)
                os.close(master)

    def test_starter_authorization_is_checked_at_the_bridge_dispatch(self):
        dispatched = threading.Event()

        def authorized():
            if threading.current_thread().name == 'kid-learn-starters':
                dispatched.set()
                return False  # revoke after readiness, before bytes go to Pi
            return True

        with provider(lambda *_: ('Unexpected request', [])) as (source, requests):
            self.assertEqual(generate(MODEL, 10, ('weather', 'animals', 'shadows'), (), threading.Event(),
                                      authorized, source=source), ())
            self.assertTrue(dispatched.is_set())
            self.assertEqual(requests, [])

    def test_stop_does_not_wait_for_a_slow_tool(self):
        started = threading.Event()
        release = threading.Event()
        events = queue.Queue()

        def tool(*_):
            started.set()
            release.wait(10)
            return []

        with provider(lambda *_: ('', [('search_topic', {'query': 'plant cells'})])) as (source, requests):
            bridge = Bridge('learn-tutor', MODEL, 10, tool, lambda *a: events.put(a), source=source)
            master, slave = pty.openpty()
            process = subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm'},
                                       stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            os.close(slave)
            def drain():
                try:
                    while os.read(master, 8192):
                        pass
                except OSError:
                    pass
            thread = threading.Thread(target=drain, daemon=True)
            thread.start()
            try:
                self.assertEqual(events.get(timeout=24)[0], 'ready')
                request = uuid4().hex
                bridge.submit(1, request, 'Tell me about plant cells.')
                self.assertEqual(events.get(timeout=12)[:3], ('busy', 1, request))
                self.assertTrue(started.wait(10))
                then = monotonic()
                bridge.stop(1, request)
                self.assertEqual(events.get(timeout=5)[:3], ('aborted', 1, request))
                self.assertLess(monotonic() - then, 5)
                self.assertFalse(release.is_set())
                self.assertEqual(len(requests), 1)
            finally:
                release.set()
                bridge.close()
                process.kill()
                process.wait(timeout=5)
                thread.join(1)
                os.close(master)
