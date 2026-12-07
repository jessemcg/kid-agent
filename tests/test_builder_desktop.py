"""Opt-in real Pi/desktop/player test with synthetic game and loopback model."""
from contextlib import contextmanager
import json
import os
import pty
from queue import Queue
import subprocess
from threading import Thread
from time import sleep
import unittest
from uuid import uuid4

from kid_agent.agent.bridge import Bridge
from kid_agent.agent.pi import PERSIST_DESKTOP, trusted_agent
from kid_agent.games.files import FileBroker
from kid_agent.player.launch import BuildPlaytest
from tests.local_provider import MODEL, provider
from tests.test_import import CARD, REPORT, Fixture, build


@unittest.skipUnless(os.getenv('KID_TEST_DESKTOP_PI') == '1', 'requires a local graphical Pi installation')
class BuilderDesktopTests(unittest.TestCase):
    def test_opt_in_environment_of_real_pi_processes_without_portal_actions(self):
        from unittest.mock import patch
        with patch.dict(os.environ, {PERSIST_DESKTOP: 'inherited'}):
            for role, variant, remember in (('create-planner', None, True), ('create-worker', None, False),
                                            ('create-worker', 'import', True), ('learn-tutor', None, True)):
                with self.subTest(role=role, variant=variant, remember=remember):
                    with self.run_worker(role, None, lambda _body, _n: ('Fixture ready.', []), variant=variant,
                                         remember_desktop=remember):
                        pass

    def test_saved_game_cwd_and_relative_read_in_both_roles(self):
        from kid_agent.agent.policy import saved_planner_tools, worker_tools
        from kid_agent.games.workspace import GameWorkspace
        for role, tools in [('create-planner', saved_planner_tools()), ('create-worker', worker_tools(direct=True))]:
            with self.subTest(role=role):
                ws = GameWorkspace({'index.html': b'<main>acorn game</main>'})
                def reply(body, n):
                    if n == 1:
                        return '', [('read_file', {'path': 'index.html', 'offset': 0})]
                    return 'Done.', []
                with self.run_worker(role, ws.call, reply, workspace=ws, tools=tools) as requests:
                    self.assertIn('acorn game', requests[-1]['messages'][-1]['content'])

    def test_staged_game_visible_to_worker_extension(self):
        self.check_game_view('create-worker')

    def test_planner_opens_and_plays_prototype_from_scratch(self):
        self.check_game_view('create-planner')

    def test_import_native_desktop_scope_and_fingerprinted_gameplay(self):
        playtest = BuildPlaytest('Scoped import fixture ' + uuid4().hex[:8])
        job = build(Fixture(), playtest)
        self.addCleanup(job.close)
        target = {}
        names = ['get_app_state', 'click', 'press_key']
        outcomes = []

        def reply(body, n):
            calls = {item['function']['name'] for item in body['tools']}
            self.assertIn('stage_source_files', calls)
            self.assertNotIn('offer_plan', calls)
            result = body['messages'][-1]['content']
            if n == 1:
                return '', [('open_playtest', {})]
            if n == 2:
                target.update(json.loads(result))
                return '', [('computer_use_linux_tools', {'tools': ['list_windows', 'setup_accessibility']})]
            if n == 3:
                outcomes.append(result)
                return '', [('computer_use_linux_tools', {'tools': names})]
            pid = target['pid']
            state = ('computer_use_linux_get_app_state', {'pid': pid})
            if n == 4:
                return '', [('computer_use_linux_get_app_state', {'pid': pid, 'include_screenshot': True})]
            if n == 5:
                outcomes.append(result)
                return '', [('computer_use_linux_get_app_state', {'pid': 1})]
            if n == 6:
                outcomes.append(result)
                sleep(2)
                return '', [state]
            if n in (7, 10):
                tree = json.loads(result)
                label = 'Plant seed' if n == 7 else 'Restart'
                val = 'Seeds: 0' if n == 7 else 'Seeds: 1'
                self.assertIn(val, result)
                self.assertNotIn('Back to games', result)
                index = next(node['index'] for node in tree['tree'] if node.get('name') == label)
                return '', [('computer_use_linux_click', dict(pid=pid, element_index=index, snapshot_id=tree['snapshot_id']))]
            if n == 8:
                self.assertIn('Gameplay input sent', result)
                return '', [('computer_use_linux_press_key', {'pid': pid, 'key': 'Ctrl+L'})]
            if n == 9:
                outcomes.append(result)
                return '', [state]
            if n == 11:
                self.assertIn('Gameplay input sent', result)
                return '', [state]
            if n == 12:
                self.assertIn('Seeds: 0', result)
                return '', [('submit_preview', CARD | REPORT)]
            return 'Done.', []

        with self.run_worker('create-worker', job.call, reply, variant='import') as requests:
            self.assertTrue(job.preview.observed)
            self.assertEqual(job.preview.test_result, REPORT['test_result'])
            self.assertEqual(len(outcomes), 4)
            self.assertTrue(all('only the current disposable player' in result for result in outcomes), outcomes)
            self.assertFalse(any('computer_use_linux_list_windows' in str(req['tools']) for req in requests))
            self.assertFalse(playtest.alive(target['pid']))

    def check_game_view(self, role):
        title = 'Desktop fixture ' + uuid4().hex[:8]
        playtest = BuildPlaytest(title)
        self.addCleanup(playtest.close)
        html = b'''<html><button onclick="this.textContent='Acorn collected'">Collect acorn</button></html>'''
        broker = FileBroker({'index.html': html}, playtest=playtest.open)
        planner = role == 'create-planner'
        def tool(name, args):
            if planner:
                self.assertEqual(name, 'open_prototype')
                return playtest.open_prototype(args['html'])
            return broker.call(name, args)

        def reply(body, n):
            if planner and n == 1:
                return '', [('open_prototype', {'html': html.decode()})]
            if n == 1:
                return '', [('open_playtest', {})]
            if n == 2:
                return '', [('computer_use_linux_tools', {'tools': ['get_app_state', 'click']})]
            if n == 3:
                sleep(2)
                return '', [('computer_use_linux_get_app_state', {'title': title, 'include_screenshot': False,
                                                                 'tree_detail': 'minimal'})]
            if n == 4:
                return '', [('computer_use_linux_click', {'window_title': title, 'role': 'button', 'name': 'Collect acorn'})]
            if n == 5:
                return '', [('computer_use_linux_get_app_state', {'title': title, 'include_screenshot': False})]
            return 'Done.', []

        with self.run_worker(role, tool, reply) as requests:
            def tools(n):
                return {item['function']['name'] for item in requests[n]['tools']}
            self.assertIn('computer_use_linux_tools', tools(0))
            self.assertNotIn('computer_use_linux_get_app_state', tools(0))
            if planner:
                self.assertIn('offer_plan', tools(0))
                self.assertNotIn('open_playtest', tools(0))
                self.assertNotIn('write_file', tools(0))
                self.assertIn('open_prototype', tools(0))
            self.assertIn('computer_use_linux_get_app_state', tools(2), requests[2]['messages'][-1]['content'])
            self.assertIn('Back to games', json.dumps(requests[-1]['messages'][-1]['content']))
            self.assertIn('Acorn collected', json.dumps(requests[-1]['messages'][-1]['content']))
            self.assertFalse(broker.submitted)

    @staticmethod
    @contextmanager
    def run_worker(role, tool, reply, **options):
        package = trusted_agent() / 'npm/node_modules/@agent-sh/computer-use-linux'
        assert (package / 'pi/extension/index.ts').is_file()
        with provider(reply) as (source, requests):
            target = source / 'npm/node_modules/@agent-sh/computer-use-linux'
            target.parent.mkdir(parents=True)
            target.symlink_to(package.resolve(), target_is_directory=True)
            events = Queue()
            bridge = Bridge(role, MODEL, 10, tool, lambda *args: events.put(args), source=source, **options)
            master, slave = pty.openpty()
            try:
                child = subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm'},
                                         stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
            finally:
                os.close(slave)
            def drain():
                try:
                    while os.read(master, 8192):
                        pass
                except OSError:
                    pass
            thread = Thread(target=drain, daemon=True)
            thread.start()
            try:
                assert (event := events.get(timeout=25)) == ('ready', 0, '', None), event
                from pathlib import Path
                if 'workspace' in options:
                    assert Path(f'/proc/{child.pid}/cwd').resolve() == options['workspace'].root
                prefix = PERSIST_DESKTOP.encode() + b'='
                process_env = Path(f'/proc/{child.pid}/environ').read_bytes().split(b'\0')
                actual = [item[len(prefix):] for item in process_env if item.startswith(prefix)]
                assert actual == ([b'1'] if role.startswith('create-') and options.get('remember_desktop') else [])
                bridge.submit(1, uuid4().hex, 'Check the game UI.')
                assert (event := events.get(timeout=15))[0] == 'busy', event
                assert (event := events.get(timeout=90))[0] == 'completed', event
                yield requests
            finally:
                bridge.close()
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                thread.join(1)
                os.close(master)
