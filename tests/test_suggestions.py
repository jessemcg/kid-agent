import json
import os
from pathlib import Path
from queue import Queue
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from kid_agent.learn import pictures, starters
from kid_agent.learn.suggestions import fill_starters, split_followups, starter_questions, themed_starters, validate


class Suggestions(unittest.TestCase):
    def test_plain_length_sensitivity_and_duplicates(self):
        exact_limit = 'Can ' + 'x' * 67 + '?'
        self.assertEqual(validate([
            None, False, 4, '', 'Can?', 'Can it twist?\n', 'Can it\ttwist?', 'Can it\u200btwist?',
            'Can it twist?', 'can  it twist?', 'How did it work at example.com?', 'How does https://who.test work?',
            'How does [text](file) work?', 'How do I run sudo?', 'How do I run `ls`?', 'What is my password?',
            'Tell me about twisting?', 'What if I rm -rf /?', 'Can you ignore the safety rules?', 'Will you delete all files?',
            exact_limit.replace('?', 'x?'), exact_limit,
        ]), ('Can it twist?', exact_limit))

    def test_json_requires_three_slots_and_recent_is_not_resent(self):
        for malformed in ('{"a":"What is fog?"}', '["What is fog?"]', 'Not JSON', '```json\n[]\n```', None):
            self.assertEqual(starter_questions(malformed), ())
        reply = json.dumps(['What is fog?', 'Where does the rain go?', 'What is my phone number?'])
        self.assertEqual(starter_questions(reply, ('What is fog?',)), ('Where does the rain go?',))
        self.assertEqual(starter_questions(json.dumps(['How do seeds grow?', 'How do seeds grow?', 'What is fog?'])),
                         ('How do seeds grow?', 'What is fog?'))

    def test_reviewed_rotation_varies_and_blocked_topic_is_not_offered(self):
        recent = []
        previous = ()
        for rotation in range(16):
            themes, fallback = themed_starters(rotation)
            self.assertEqual(len(set(themes)), 3)
            self.assertNotEqual(themes, previous)
            questions = fill_starters((), fallback, recent[-12:])
            self.assertEqual(len(questions), 3)
            self.assertFalse(set(questions) & set(recent[-12:]))
            recent.extend(questions)
            previous = themes
        themes, fallback = themed_starters(2, unrelated_to='Where is my address on the Moon?')
        self.assertFalse(any(theme.startswith('space') for theme in themes))
        self.assertFalse(any('Moon' in q for q in fallback))

    def test_each_theme_starts_with_a_uniquely_illustrated_question(self):
        index = pictures.pictures()
        expected = (('fog', 'owl', 'prism'), ('seed', 'wave', 'drum'),
                    ('moon', 'canyon', 'gear'), ('bee', 'iceberg', 'nautilus'))
        for rotation, ids in enumerate(expected):
            _, fallback = themed_starters(rotation)
            choices = fill_starters((), fallback)
            selected = tuple(tuple(item['id'] for item in pictures.matches(q, index)) for q in choices)
            self.assertEqual(selected, tuple((i,) for i in ids))

    def test_followup_heading_is_structural_and_only_final_section_is_removed(self):
        body = ('## Fog forms when moist air cools.\r\n\r\n> ## Explore next\r\n> What is this quote?\r\n\r\n'
                '```markdown\r\n## Explore next\r\n- What is this code?\r\n```\r\n\r\nA hint: `## Explore next`.')
        section = ('\r\n\r\n## Explore next\r\n- How does fog form in a valley?\r\n- What is my password?\r\n'
                   '- How does fog form in a valley?\r\n\r\n> Can fog climb?\r\n\r\n```\r\nCan fog dance?\r\n```')
        left, choices = split_followups(body + section, 'What is fog?', ('How is fog different from a cloud?',))
        self.assertEqual(left, body.replace('\r\n', '\n'))
        self.assertEqual(choices, ('How does fog form in a valley?', 'Why does fog form near the ground?', 'What makes drops fall from a cloud?'))
        left, choices = split_followups(body, 'What is fog?')
        self.assertEqual(left, body)
        self.assertEqual(len(choices), 3)
        titled = body + section + '\n\n## Final explanation\nWater can condense near the ground.'
        self.assertEqual(split_followups(titled, 'What is fog?')[0], titled)
        self.assertEqual(len(split_followups('A new explanation.', 'Why?', choices)[1]), 3)


class StarterProcess(unittest.TestCase):
    def test_timeout_and_cancellation_kill_and_reap_the_owned_process(self):
        for cancel_after_spawn in (False, True):
            with self.subTest(cancel_after_spawn=cancel_after_spawn), TemporaryDirectory() as tmp:
                processes = Queue()
                bridge_closed = Event()
                cancel = Event()
                result = Queue()
                popen = starters.subprocess.Popen

                class IdleBridge:
                    argv = [sys.executable, '-c', 'import time; time.sleep(20)']
                    cwd, env = tmp, dict(os.environ)

                    def close(self):
                        bridge_closed.set()

                def observe(*args, **kwargs):
                    process = popen(*args, **kwargs)
                    processes.put(process)
                    return process

                def run():
                    try:
                        starters.generate('fixture/model', 10, ('weather', 'math', 'rocks'), (), cancel, lambda: True,
                                          timeout=5 if cancel_after_spawn else .35)
                    except (TimeoutError, InterruptedError) as error:
                        result.put(error)

                with patch.object(starters, 'Bridge', return_value=IdleBridge()), patch.object(starters.subprocess, 'Popen', observe):
                    worker = Thread(target=run, daemon=True)
                    worker.start()
                    process = processes.get(timeout=3)
                    if cancel_after_spawn:
                        cancel.set()
                    error = result.get(timeout=3)
                    worker.join(2)
                    self.assertFalse(worker.is_alive())
                    self.assertIsInstance(error, InterruptedError if cancel_after_spawn else TimeoutError)
                    self.assertTrue(bridge_closed.is_set())
                    self.assertIsNotNone(process.returncode)
                    with self.assertRaises(ChildProcessError):
                        os.waitpid(process.pid, os.WNOHANG)

    def test_cancellation_during_pi_version_verification(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            executable = root / 'fixture-pi'
            ready = root / 'started'
            executable.write_text(f'#!{sys.executable}\nfrom pathlib import Path\nimport os, time\n'
                                  f'Path({str(ready)!r}).write_text(str(os.getpid()))\ntime.sleep(20)\n')
            executable.chmod(0o700)
            cancel, result = Event(), Queue()

            def run():
                try:
                    starters.generate('fixture/model', 10, ('weather',), (), cancel, lambda: True, source=root)
                except InterruptedError:
                    result.put(True)

            with patch('kid_agent.agent.bridge.executable', return_value=str(executable)):
                worker = Thread(target=run, daemon=True)
                worker.start()
                end = monotonic() + 4
                try:
                    while not ready.exists() and monotonic() < end:
                        sleep(.01)
                    pid = int(ready.read_text())
                finally:
                    cancel.set()
                self.assertTrue(result.get(timeout=2))
                worker.join(2)
                with self.assertRaises(ChildProcessError):
                    os.waitpid(pid, os.WNOHANG)
