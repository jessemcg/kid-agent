import json
import os
from pathlib import Path
from queue import Queue
from random import Random
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from kid_agent.learn import starters
from kid_agent.learn.suggestions import StarterRotation, THEMES, THEME_WORDS, fill_starters, split_followups, starter_questions, validate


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

    def test_starter_deck_covers_all_themes_and_rotates_reviewed_questions(self):
        self.assertEqual(len(THEMES), len(THEME_WORDS))
        bank = dict(THEMES)
        self.assertEqual(len(bank), 29)
        self.assertTrue({'history', 'computers', 'math concepts', 'engineering concepts', 'children’s books'}
                        <= {theme.split(' (', 1)[0] for theme in bank})
        for seed in range(5):
            with self.subTest(seed=seed):
                rotation = StarterRotation(Random(seed))
                recent, drawn = [], []
                previous = set()
                for _ in range(len(bank)):  # Three complete decks, including groups that cross a boundary.
                    themes, fallback = rotation.draw()
                    self.assertEqual(len(set(themes)), 3)
                    self.assertFalse(set(themes) & previous)
                    questions = fill_starters((), fallback, recent[-12:])
                    offset = len(drawn)
                    self.assertEqual(questions, tuple(bank[theme][(offset + i) // len(bank)] for i, theme in enumerate(themes)))
                    recent.extend(questions)
                    drawn.extend(themes)
                    previous = set(themes)
                for start in range(0, len(drawn), len(bank)):
                    self.assertEqual(set(drawn[start:start + len(bank)]), bank.keys())
                self.assertEqual(len(set(recent)), 87)

    def test_shuffled_launches_differ_and_a_blocked_topic_is_not_offered(self):
        decks = [StarterRotation(Random(seed)) for seed in (0, 1)]
        self.assertNotEqual(decks[0].draw()[0], decks[1].draw()[0])
        self.assertNotEqual(decks[0].draw()[0], decks[1].draw()[0])
        deck, control = [StarterRotation(Random(2)) for _ in range(2)]
        self.assertEqual(deck.draw(), control.draw())
        fallback = deck.unrelated('Where is my address on the Moon?')
        self.assertFalse(set(dict(THEMES)[next(name for name, _ in THEMES if name.startswith('space'))]) & set(fallback))
        self.assertEqual(deck.draw(), control.draw())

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
