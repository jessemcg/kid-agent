import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

from kid_agent.agent.policy import prompt
from kid_agent.player import evdev as ev
from kid_agent.player.gamepad import Controls, Delivery, standard_mode


def state(changes):
    values = list(ev.NEUTRAL)
    for i, v in changes.items():
        values[i] = v
    return tuple(values)


class Devices(unittest.TestCase):
    def test_filter_before_open_numeric_order_and_recheck(self):
        caps = (11, 1 << ev.SOUTH, 3)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for number, keys in [(1, 1 << 30), (3, 1 << 272), (2, 0), (10, 0), (20, 0)]:
                node = root / f'event{number}'
                path = node / 'device/capabilities'
                path.mkdir(parents=True)
                (node / 'dev').write_text('13:64')
                (path / 'ev').write_text('b')
                (path / 'key').write_text(f'1000000000000 0 0 0 {keys:x}')
                (path / 'abs').write_text('3')
            info = Mock(st_mode=stat.S_IFCHR, st_rdev=os.makedev(13, 64))
            with (patch.object(os, 'open', side_effect=[PermissionError(), 50, 51]) as opened,
                  patch.object(os, 'fstat', return_value=info), patch.object(os, 'close') as close,
                  patch.object(ev, '_bits', side_effect=[11, 0, 3, *caps]), patch.object(ev, 'Pad') as pad):
                self.assertEqual(ev.discover(root), (pad.return_value, False))
                self.assertEqual([c.args[0].name for c in opened.call_args_list], ['event2', 'event10', 'event20'])
                self.assertEqual(opened.call_args.args[1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
                close.assert_called_once_with(50)
                pad.assert_called_once_with(51, 3, False)
            with patch.object(os, 'open', side_effect=PermissionError()):
                self.assertEqual(ev.discover(root), (None, True))
            with (patch.object(os, 'open', return_value=42), patch.object(os, 'close') as close,
                  patch.object(os, 'fstat', return_value=Mock(st_mode=stat.S_IFREG)), patch.object(ev, '_bits') as bits):
                self.assertEqual(ev.discover(root), (None, True))
                bits.assert_not_called()
                self.assertEqual(close.call_args_list, [call(42)] * 3)
        self.assertFalse(ev.matches(15, caps[1], 3))
        self.assertFalse(ev.matches(11, caps[1], 1))
        self.assertTrue(ev.matches(3, caps[1] | sum(1 << n for n in ev.DPAD), 0))

    @staticmethod
    def make(xpad=True, axes=0x3003f):
        def get(fd, number, size):
            if number == 0x18:
                return bytes(size)
            lo, hi = (0, 255) if number - 0x40 in (2, 5) else (-100, 100)
            return ev.ABS_INFO.pack(0, lo, hi, 0, 0, 0)
        with patch.object(ev, '_get', side_effect=get):
            return ev.Pad(7, axes, xpad)

    def test_ranges_aliases_and_directions(self):
        pad = self.make()
        pad.raw.update({0: 15, 1: -150, 3: 100, 4: -57, 5: 128, 2: 300, 16: 1, 17: -1})
        pad.keys = 1 << 0x133
        self.assertEqual(pad.state(), state({1: -1, 2: 1, 3: -.4941, 6: 1, 10: 1, 11: .502, 16: 1, 19: 1}))
        pad = self.make(False, sum(1 << i for i in range(18, 22)))
        pad.raw.update({18: -50, 19: 0, 20: 100, 21: 50})
        self.assertEqual(pad.state(), state({8: .5, 9: .25, 10: .75, 11: 1}))
        pad = self.make(False, 0)
        pad.keys = sum(1 << k for k in (0x133, 0x138, 0x139, 0x13c, 0x221, 0x222))
        self.assertEqual(pad.state(), state({7: 1, 10: 1, 11: 1, 20: 1, 17: 1, 18: 1}))

    def test_frames_drop_resync_and_partial_reads(self):
        pad = self.make(axes=0)
        def frames(*events):
            raw = b''.join(ev.EVENT.pack(0, 0, *e) for e in events)
            with patch.object(os, 'read', return_value=raw):
                return list(pad.frames())
        syn = (0, 0, 0)
        self.assertEqual(frames((1, ev.SOUTH, 1)), [])
        self.assertEqual(frames(syn, (1, ev.SOUTH, 0), syn), [state({4: 1}), ev.NEUTRAL])
        self.assertEqual(frames((0, 3, 0), (1, ev.SOUTH, 1)), [None])
        with patch.object(ev, '_bits', return_value=1 << 0x13b):
            self.assertEqual(frames(syn), [state({13: 1})])
        with self.assertRaises(ValueError):
            frames((1, ev.SOUTH, 3))
        with patch.object(os, 'read', return_value=b'x'), self.assertRaises(ValueError):
            list(pad.frames())


class Routing(unittest.TestCase):
    def test_compatibility(self):
        c = Controls(False)
        def feed(changes):
            return c.update(state(changes))
        for _ in range(2):
            c.reset()
            self.assertIsNone(feed({4: 1}))
            self.assertIsNone(feed({}))
            self.assertIsNone(feed({0: .49}))
            self.assertEqual(feed({0: .5, 1: -1, 11: .5}), ((1, 0, 0, 1, 1, 0), True))
            self.assertIsNone(feed({0: .36, 1: -1, 11: .36, 4: 1, 19: 1}))
            self.assertIsNone(feed({0: .35, 1: -1, 11: .35, 4: 1, 19: 1}))
            self.assertEqual(feed({}), ((0,) * 6, True))

    def test_slow_renderer_taps_overflow_and_motion(self):
        view, glib = Mock(), Mock()
        d = Delivery(view, False, glib)
        d.input(ev.NEUTRAL)
        for _ in range(9):
            d.input(state({13: 1}))
            d.input(ev.NEUTRAL)
        self.assertEqual(view.evaluate_javascript.call_count, 1)
        self.assertEqual(list(d.pending), [((), True)])
        self.assertFalse(d.controls.armed)
        d.finished(view, None)
        self.assertEqual(view.evaluate_javascript.call_args.args[0], 'void window.__kidPad([])')
        d = Delivery(view, True, glib)
        d.input(ev.NEUTRAL)
        d.input(state({11: .01}))
        self.assertFalse(d.busy)
        with patch('time.monotonic', return_value=1):
            for n in range(10000):
                d.input(state({1: .1 + n / 20000}))
            self.assertEqual(len(d.pending), 1)
            d.finished(view, None)
            glib.timeout_add.assert_called_once()
            d.close()
            glib.source_remove.assert_called_once()
            self.assertFalse(d.pending)

    def test_noise_validation_and_rearming(self):
        view, glib = Mock(), Mock()
        d = Delivery(view, True, glib)
        for invalid in ((0,), state({0: float('nan')}), state({20: -1}), state({4: '1'})):
            with self.assertRaises(ValueError):
                d.input(invalid)
        for n in range(10):
            d.input(state({10: n / 1000}))
        view.evaluate_javascript.assert_not_called()
        d.input(state({10: .3}))
        d.reset()
        d.input(state({10: .4}))
        d.finished(view, None)
        self.assertEqual(view.evaluate_javascript.call_args.args[0], 'void window.__kidPad([])')
        self.assertFalse(d.controls.armed)
        d.input(ev.NEUTRAL)
        self.assertTrue(d.controls.armed)
        d.close()
        d.finished(view, None)
        self.assertEqual(view.evaluate_javascript.call_count, 2)

    def test_marker_and_prompts(self):
        marker = b'<meta name="kidagent-gamepad" content="standard">'
        self.assertTrue(standard_mode(b'<html><head>' + marker + b'</head></html>'))
        bad = marker.replace(b'standard', b'Standard')
        for html in (b'', bad, marker + bad, marker * 2, marker[:-1], marker[:-1] + b' content="bad">',
                     b'<!--' + marker + b'-->', b'<script>' + marker + b'</script>', b'<textarea>' + marker + b'</textarea>'):
            self.assertFalse(standard_mode(html), html)
        for role, variant in [('create-worker', 'import'), ('create-planner', None), ('create-worker', None)]:
            assembled = prompt(role, 9, variant=variant)
            for text in (marker.decode(), 'navigator.getGamepads()?.[0]', 'Start → Enter', 'physical testing'):
                self.assertIn(text, assembled)
