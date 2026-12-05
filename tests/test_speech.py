import hashlib
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Timer
import unittest
from unittest.mock import patch

from kid_agent.learn import speech, speech_worker
from kid_agent.learn.suggestions import split_followups
from kid_agent.ui.markdown import parts


class SpeechTests(unittest.TestCase):
    def test_spoken_body_after_followups(self):
        markdown = ('# 🌙 **Motion**\n\n- It moves **29.5 km** [2, 3] at 24 °C.\n'
                    '- Read [a label](https://example.invalid/topic) or https://example.invalid.\n\n'
                    '---\n\n## References\n- An article.\n\n## More\nThis is real prose.\n\n'
                    '## Explore next\n- Why is the Moon bright?')
        body, _ = split_followups(markdown, 'Do not read the question')
        self.assertEqual(speech.spoken_text(parts(body)),
                         'Motion.\nIt moves 29.5 km at 24 °C.\nRead a label or\nMore.\nThis is real prose.')
        self.assertEqual(speech.spoken_text(parts('---\n\n✨')), '')

    def test_heading_pause_is_only_added_to_spoken_headings(self):
        for title, spoken in [('How rain forms', 'How rain forms.'), ('Your turn:', 'Your turn.'),
                              ('Why clouds?', 'Why clouds?'), ('Look up!', 'Look up!'),
                              ('Step one.', 'Step one.'), ('“What next?”', '“What next?”')]:
            with self.subTest(title=title):
                spans = list(parts(f'### {title}\n\nA body line'))
                self.assertEqual(speech.spoken_text(spans), f'{spoken}\nA body line')
                self.assertIn((title, ('heading',)), spans)

    def test_pumice_section_labels_without_markdown_heading_tags(self):
        answer = ('🌋 A rock made of bubbles\n\nPumice is a rock born in a volcano.\n\n'
                  '🫧 **Why it floats**\n\nThink of a **foam** pool noodle.\n\n'
                  '**How it reaches the ocean**\n\nRivers carry it.\n\n'
                  'Explore next\n\n- Why does a fizzy drink bubble up?')
        self.assertEqual(speech.spoken_text(parts(answer)).split('\n'), [
            'A rock made of bubbles.', 'Pumice is a rock born in a volcano.', 'Why it floats.',
            'Think of a foam pool noodle.', 'How it reaches the ocean.', 'Rivers carry it.'])

    def test_utf16_limit_and_canonical_wave(self):
        self.assertTrue(speech.valid_request('zoey', '🙂' * 16_000))
        self.assertFalse(speech.valid_request('zoey', '🙂' * 16_001))
        self.assertFalse(speech.valid_request('someone-else', 'text'))
        self.assertFalse(speech.valid_request('easton', 'text\0'))
        for wav in (speech.wav_header(0), speech.wav_header(2), speech.wav_header(3) + b'123'):
            with self.assertRaises(speech.SpeechError):
                speech.validate_wav(wav)
        speech.validate_wav(speech.wav_header(2) + b'12')
        self.assertEqual(speech.MAX_WAV, 44 + 300 * 24_000 * 2)

    def test_digest_and_non_file_rejection(self):
        speech.verify_bundle()
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / 'test.txt'
            payload = b'hello'
            sample.write_bytes(payload)
            with patch.object(speech, 'ASSETS', ((sample.name, len(payload), hashlib.sha256(payload).hexdigest()),)):
                self.assertEqual(speech.verify_bundle(root), root)
                sample.write_bytes(b'wrong')
                with self.assertRaisesRegex(ValueError, 'does not match'):
                    speech.verify_bundle(root)
                sample.unlink()
                with self.assertRaisesRegex(ValueError, 'unavailable'):
                    speech.verify_bundle(root)
                sample.symlink_to(speech.BUNDLE / 'config.json')
                with self.assertRaises(ValueError):
                    speech.verify_bundle(root)

    def test_cpu_guard_before_spawn_and_before_import(self):
        with TemporaryDirectory() as tmp:
            flags = Path(tmp) / 'cpuinfo'
            good = 'flags\t: ' + ' '.join(sorted(speech._X86_V3)) + '\n'
            flags.write_text(good)
            self.assertTrue(speech.can_load('x86_64', flags))
            flags.write_text(good + good.replace('avx2', ''))  # one unsupported logical CPU
            self.assertFalse(speech.can_load('x86_64', flags))
            self.assertTrue(speech.can_load('aarch64', flags))
            self.assertFalse(speech.can_load('i686', flags))
        with patch.object(speech, 'can_load', return_value=False), patch.object(speech.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(speech.SpeechError, 'not supported'):
                speech.prepare('zoey', 'Text', Event())
            spawn.assert_not_called()
        with (patch.object(speech_worker, 'can_load', return_value=False), patch.object(speech_worker, 'restrict_network'),
              patch.object(speech_worker.resource, 'setrlimit'), patch.object(speech_worker.ctypes, 'CDLL') as libc,
              patch.object(speech_worker, 'synthesize') as synth):
            libc.return_value.prctl.return_value = 0
            self.assertEqual(speech_worker.main(), 2)
            synth.assert_not_called()

    def test_network_blocked_in_child(self):
        # Do not install seccomp in the test runner or give the probe a socket fd.
        code = '''
from kid_agent.player.isolation import restrict_network
import socket
restrict_network()
for family in (socket.AF_INET, socket.AF_INET6):
    try:
        with socket.socket(family):
            raise AssertionError('IP socket unexpectedly opened')
    except PermissionError:
        pass
print('blocked')
'''
        result = subprocess.run([sys.executable, '-BEs', '-c', code], cwd=speech.PACKAGE_ROOT,
                                capture_output=True, env={}, timeout=5, check=True)
        self.assertEqual(result.stdout, b'blocked\n')

    def test_supervisor_bounds_and_reaps_without_answer_in_argv_or_environment(self):
        popen = subprocess.Popen
        text = 'Fixture words not in argv'
        for mode in ('cancel', 'timeout', 'oversize', 'bad-header', 'worker-failure', 'ok'):
            with self.subTest(mode=mode):
                worker = []
                expected_wav = speech.wav_header(4) + b'abcd'
                tail = {'cancel': 'time.sleep(10)', 'timeout': 'time.sleep(10)',
                        'oversize': "sys.stdout.buffer.write(b'x' * 50_000)",
                        'bad-header': "sys.stdout.buffer.write(b'x' * 48)",
                        'worker-failure': 'sys.exit(3)',
                        'ok': f'sys.stdout.buffer.write({expected_wav!r})'}[mode]
                pref = f'import sys,time; assert sys.stdin.buffer.read() == {("zoey\n" + text).encode()!r}; '
                cancel = Event()
                timer = None
                def spawn(args, **kwargs):
                    nonlocal timer
                    self.assertEqual(args[0], sys.executable)
                    self.assertNotIn(text, ' '.join(args))
                    self.assertNotIn('HF_TOKEN', kwargs['env'])
                    self.assertNotIn('XDG_CONFIG_HOME', kwargs['env'])
                    process = popen([sys.executable, '-c', pref + tail], **kwargs)
                    worker.append(process)
                    if mode == 'cancel':
                        timer = Timer(.12, cancel.set)
                        timer.start()
                    return process
                with (patch.object(speech, 'can_load', return_value=True),
                      patch.object(speech.subprocess, 'Popen', side_effect=spawn),
                      patch.multiple(speech, WATCHDOG=.25 if mode == 'timeout' else 5, MAX_WAV=400),
                      patch.dict(os.environ, {'HF_TOKEN': 'synthetic-sentinel'})):
                    reason = {'timeout': speech.TIMEOUT, 'oversize': speech.TOO_LONG,
                              'bad-header': speech.FAILED, 'worker-failure': speech.MISSING}.get(mode)
                    if reason:
                        with self.assertRaises(speech.SpeechError) as error:
                            speech.prepare('zoey', text, cancel)
                        self.assertEqual(str(error.exception), reason)
                    else:
                        self.assertEqual(speech.prepare('zoey', text, cancel), None if mode == 'cancel' else expected_wav)
                    if timer is not None:
                        timer.join()
                self.assertIsNotNone(worker[0].returncode)
                self.assertTrue(worker[0].stdout.closed and worker[0].stdin.closed)
