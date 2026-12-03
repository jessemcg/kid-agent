"""Opt-in real Pi/desktop/player test with synthetic game and loopback model."""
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
from kid_agent.agent.pi import trusted_agent
from kid_agent.games.files import FileBroker
from kid_agent.player.launch import BuildPlaytest
from tests.local_provider import MODEL, provider


@unittest.skipUnless(os.getenv('KID_TEST_DESKTOP_PI') == '1', 'requires a local graphical Pi installation')
class BuilderDesktopTests(unittest.TestCase):
    def test_staged_game_visible_to_worker_extension(self):
        self.check_game_view('create-worker')

    def test_existing_game_visible_to_planner_extension(self):
        self.check_game_view('create-planner')

    def check_game_view(self, role):
        package = trusted_agent() / 'npm/node_modules/@agent-sh/computer-use-linux'
        self.assertTrue((package / 'pi/extension/index.ts').is_file())
        title = 'Desktop fixture ' + uuid4().hex[:8]
        playtest = BuildPlaytest(title)
        self.addCleanup(playtest.close)
        html = b'''<html><button onclick="this.textContent='Acorn collected'">Collect acorn</button></html>'''
        broker = FileBroker({'index.html': html}, playtest=playtest.open)
        planner = role == 'create-planner'
        if planner:
            broker.call('open_playtest', {})  # Fixture opens a view; planner has no staging tools.
        def reply(body, n):
            if planner:
                n += 1
                if n == 4:
                    return 'I see the Collect acorn button.', []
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

        with provider(reply) as (source, requests):
            target = source / 'npm/node_modules/@agent-sh/computer-use-linux'
            target.parent.mkdir(parents=True)
            target.symlink_to(package.resolve(), target_is_directory=True)
            events = Queue()
            bridge = Bridge(role, MODEL, 10, None if planner else broker.call, lambda *args: events.put(args), source=source)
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
                self.assertEqual(events.get(timeout=25), ('ready', 0, '', None))
                bridge.submit(1, uuid4().hex, 'Check the game UI.')
                self.assertEqual(events.get(timeout=15)[0], 'busy')
                self.assertEqual(events.get(timeout=90)[0], 'completed')
                def tools(n):
                    return {item['function']['name'] for item in requests[n]['tools']}
                self.assertIn('computer_use_linux_tools', tools(0))
                self.assertNotIn('computer_use_linux_get_app_state', tools(0))
                if planner:
                    self.assertIn('offer_plan', tools(0))
                    self.assertNotIn('open_playtest', tools(0))
                    self.assertNotIn('write_file', tools(0))
                    self.assertIn('computer_use_linux_get_app_state', tools(1))
                    self.assertIn('Collect acorn', json.dumps(requests[-1]['messages'][-1]['content']))
                    return
                self.assertIn('computer_use_linux_get_app_state', tools(2), requests[2]['messages'][-1]['content'])
                self.assertIn('Back to games', json.dumps(requests[-1]['messages'][-1]['content']))
                self.assertIn('Acorn collected', json.dumps(requests[-1]['messages'][-1]['content']))
                self.assertFalse(broker.submitted)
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
