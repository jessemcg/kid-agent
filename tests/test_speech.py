from contextlib import nullcontext
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Timer
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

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
        recording = speech.Recording()
        recording.append(b'12')
        with self.assertRaises(speech.SpeechError):
            recording.wav()
        recording.complete = True
        self.assertEqual(recording.wav(), speech.wav_header(2) + b'12')
        self.assertEqual(speech.MAX_PCM, 14_400_000)

    def test_start_cushion_uses_frame_arrival_not_poll_time(self):
        block = b'xy' * (speech.FRAME_BYTES // 2)
        for gap, target in ((.040, 2), (.051, 16)):
            with self.subTest(gap=gap), patch.object(speech, 'monotonic', side_effect=[1, 1 + gap]):
                recording = speech.Recording()
                for i in range(1, 17):
                    recording.append(block)
                    self.assertEqual(recording.status(), (i * len(block), i >= target))
        recording = speech.Recording()
        recording.append(block)
        self.assertFalse(recording.status()[1])
        recording.complete = True
        self.assertTrue(recording.status()[1])

    def test_worker_frames_native_chunks_without_splitting_the_text(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('NumPy is only installed on platforms with the Phonon wheel')

        class NativeChunks:
            sample_rate = 24_000

            def __iter__(self):
                yield np.ones(100, dtype=np.float32)
                yield -np.ones(3800, dtype=np.float32)

        class Pipe(io.BytesIO):
            def __init__(self):
                super().__init__()
                self.flushed = []

            def flush(self):
                self.flushed.append(self.tell())

        tts = Mock()
        tts.stream.return_value = nullcontext(NativeChunks())
        ptts = SimpleNamespace(TTS=Mock(return_value=tts), set_num_threads=Mock())
        output = Pipe()
        text = 'First heading.\nA whole answer.'
        with patch.dict(sys.modules, ptts=ptts):
            speech_worker.synthesize(speech.BUNDLE, text, 'easton', output)
        tts.stream.assert_called_once_with(text, voice=speech.CATALOG_IDS['easton'])
        ptts.set_num_threads.assert_called_once_with(1)
        last = 3900 * 2 - 2 * speech.FRAME_BYTES
        pos = len(speech.PCM_HEADER)
        flushed = []
        for n in (speech.FRAME_BYTES, speech.FRAME_BYTES, last, 4):
            pos += 4 + n  # final record is a zero length plus the total
            flushed.append(pos)
        self.assertEqual(output.flushed, flushed)
        wire = output.getvalue()
        parser = speech._Frames()
        with patch.object(speech, 'MAX_PCM', 7800):  # exactly at the cap is valid
            chunks = [frame for byte in wire for frame in parser.feed(bytes([byte]))]
        self.assertTrue(parser.ended)
        self.assertEqual([len(block) for block in chunks], [3840, 3840, 120])
        self.assertEqual(b''.join(chunks), b'\xff\x7f' * 100 + b'\x01\x80' * 3800)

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
                speech.stream('zoey', 'Text', Event(), self.fail)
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
        count = speech.PCM_COUNT.pack
        header = speech.PCM_HEADER
        n = speech.FRAME_BYTES
        pcm = b'ab' * (n // 2)
        frame = count(n) + pcm
        short = count(4) + b'last'
        end = count(0) + count(n + 4)
        wire = header + frame + short + end
        cases = [
            ('fragmented', wire, '', None, [pcm, b'last']),
            ('oversize', header + frame + frame + count(2), '', speech.TOO_LONG, [pcm, pcm]),
            ('bad version', header[:4] + b'\xff' + wire[5:], '', speech.FAILED, []),
            ('bad format', header[:-1] + b'\xff' + wire[len(header):], '', speech.FAILED, []),
            ('long frame', header + count(n + 2), '', speech.FAILED, []),
            ('odd frame', header + count(3) + b'abc', '', speech.FAILED, []),
            ('short not last', header + short + frame, '', speech.FAILED, []),
            ('empty', header + count(0) * 2, '', speech.FAILED, []),
            ('truncated header', header[:-1], '', speech.FAILED, []),
            ('truncated frame', header + frame[:-1], '', speech.FAILED, []),
            ('missing end', header + frame, '', speech.FAILED, [pcm]),
            ('truncated end', wire[:-1], '', speech.FAILED, [pcm]),
            ('bad total', wire[:-4] + count(n), '', speech.FAILED, [pcm]),
            ('trailing', wire + b'!', '', speech.FAILED, [pcm]),
            ('worker failure', b'', 'sys.exit(3)', speech.MISSING, []),
            ('failed after valid audio', wire, 'sys.exit(1)', speech.FAILED, [pcm, b'last']),
            ('stalled pipe', header + frame, 'time.sleep(10)', speech.TIMEOUT, [pcm]),
            ('EOF without exit', wire, 'os.close(1); time.sleep(10)', speech.TIMEOUT, [pcm, b'last']),
            ('cancel', header + frame, 'time.sleep(10)', None, [pcm]),
        ]
        for mode, output, tail, reason, expected in cases:
            with self.subTest(mode=mode):
                worker, heard, stopped = [], [], []
                cancel = Event()
                timer = None

                def spawn(args, **kwargs):
                    self.assertEqual(args[0], sys.executable)
                    self.assertNotIn(text, ' '.join(args))
                    self.assertNotIn('HF_TOKEN', kwargs['env'])
                    self.assertNotIn('XDG_CONFIG_HOME', kwargs['env'])
                    # Force splits inside the header, length and data. The trailing
                    # byte is a later pipe read, after the parser has accepted EOS.
                    code = f'''import os,sys,time
assert sys.stdin.buffer.read() == {('zoey\n' + text).encode()!r}
output = {output!r}
start = 0
for end in (1, 7, {len(header) + 1}, {len(header) + 13}, {len(wire)}, len(output)):
    os.write(1, output[start:end])
    start = end
    time.sleep(.008)
{tail}
'''
                    process = popen([sys.executable, '-c', code], **kwargs)
                    worker.append(process)
                    return process

                def on_pcm(frame):
                    nonlocal timer
                    heard.append(frame)
                    if mode == 'cancel':
                        def stop():
                            stopped.append(monotonic())
                            cancel.set()
                        timer = Timer(.02, stop)
                        timer.start()

                with (patch.object(speech, 'can_load', return_value=True),
                      patch.object(speech.subprocess, 'Popen', side_effect=spawn),
                      patch.multiple(speech, WATCHDOG=.25 if reason == speech.TIMEOUT else 5, MAX_PCM=2 * n),
                      patch.dict(os.environ, {'HF_TOKEN': 'synthetic-sentinel'})):
                    if reason:
                        with self.assertRaises(speech.SpeechError) as error:
                            speech.stream('zoey', text, cancel, on_pcm)
                        self.assertEqual(str(error.exception), reason)
                    else:
                        self.assertIs(speech.stream('zoey', text, cancel, on_pcm), mode != 'cancel')
                    if timer is not None:
                        timer.join()
                        self.assertLess(monotonic() - stopped[0], .250)
                if mode == 'trailing' and heard[-1:] == [b'last']:
                    heard.pop()  # EOS looked valid if the extra byte was in a later read.
                self.assertEqual(heard, expected)
                self.assertIsNotNone(worker[0].returncode)
                self.assertTrue(worker[0].stdout.closed and worker[0].stdin.closed)
