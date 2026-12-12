"""Disposable GTK Learn answer with a real loopback Tutor and pi-openui viewer."""
import os
import sys
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.conversation_acceptance import ConversationAcceptance, content, native_keys, picture_fixture
from tests.test_visual import BODY, CHART_VIEW, add_package, frame_text, frame_words, installed
from kid_agent.agent.policy import ROLES
from kid_agent.learn.visual import Frame
from kid_agent.settings import Preferences
from kid_agent.ui import read_aloud
from kid_agent.ui.visual_answer import TEXT_ICON, VISUAL_ICON
from gi.repository import Adw, GLib, Gtk

QUESTION = 'How tall did the seedling get?'
FOLLOW = 'How could I measure a seedling?'
FOLLOW_BODY = 'Use a ruler. Start at the soil and measure straight up to the tip.'
FOLLOW_VISUAL = ('root = Stack([Text("Measuring a seedling","heading"),'
                 'Faq([FaqItem("Where do I start?","At the soil, then measure straight up to the tip.")],false)])')
MARKDOWN = ('## Seedling height\n\nThe heights on days 1, 2 and 3 were **2, 4 and 7 cm**. '
            'This is [one plant](https://example.invalid/fixture-reference), not a rule.'
            '\n\n## Explore next\n- ' + FOLLOW + '\n- Why do seedlings need light?\n- What helps a seed germinate?')


class VisualAcceptance(ConversationAcceptance):
    def prepare_visual(self):
        package = installed(self)
        self.fail_followup = self.fail_visual = False
        self.hold_visual = None

        def reply(req, _):
            names = {t['function']['name'] for t in req.get('tools', [])}
            tail = req['messages'][-1]
            if names == {'render_widget'}:
                if self.hold_visual:
                    self.hold_visual.wait(8)
                if self.fail_visual:
                    return 'I did not draw a visual.', []
                if tail['role'] == 'user':
                    prior = [m['content'] for m in req['messages'] if m['role'] == 'assistant'][-1]
                    return '', [('render_widget', {'source': FOLLOW_VISUAL if 'Use a ruler' in str(prior) else CHART_VIEW})]
                return 'Ready.', []
            if names == set(ROLES['learn-tutor']):
                return (MARKDOWN if QUESTION in str(tail) else '' if self.fail_followup else FOLLOW_BODY), []
            return '["Why does fog form?", "How does ice melt?", "Why are shadows long?"]', []

        def fixture_provider(*args, **kwargs):
            from contextlib import contextmanager
            from tests.local_provider import provider

            @contextmanager
            def wrapped():
                with provider(*args, **kwargs) as (source, requests):
                    add_package(source, package)
                    yield source, requests
            return wrapped()

        with patch('tests.conversation_acceptance.provider', fixture_provider):
            self.requests = self.fixture(reply, reasoning=True)
        self.window.set_title('Kid Agent — visual fixture')
        self.send(QUESTION)
        c = self.learn
        self.visual = c.visual
        self.wait(lambda: c.displayed is not None and not c.busy and self.visual.action.get_mapped())
        self.assertEqual(self.visual.answer.body, BODY)
        self.assertEqual(self.visual.answer.presentation.question, QUESTION)
        self.assertIs(self.visual.answer.bridge, c.bridge)
        self.assert_visual_icon('Make a visual')
        theme = Gtk.IconTheme.get_for_display(self.window.get_display())
        for name in (VISUAL_ICON, TEXT_ICON):
            self.assertTrue(theme.has_icon(name))
            icon = theme.lookup_icon(name, [], 16, 1, Gtk.TextDirection.LTR, Gtk.IconLookupFlags.FORCE_SYMBOLIC)
            self.assertTrue(icon.props.is_symbolic)
            self.assertEqual(icon.get_file().get_basename(), f'{name}.svg')
        turn = c.displayed
        c.show_picture(turn, picture_fixture('seedling').metadata, picture_fixture('seedling').pixbuf)
        c.entry.set_text('This draft stays here')
        return c, self.visual

    def assert_visual_icon(self, name, icon=VISUAL_ICON):
        action = self.visual.action
        self.assertIsInstance(action.get_child(), Gtk.Image)
        self.assertEqual(action.get_icon_name(), icon)
        self.assertEqual(action.get_tooltip_text(), name)

    def render_visual(self):
        v = self.visual
        before = len(self.requests)
        self.actionable(v.action).emit('clicked')
        self.assertTrue(v.spinner.get_mapped() and v.spinner.get_spinning())
        v.action.emit('clicked')  # no duplicate turn
        self.wait(lambda: v.mode and v.frame and v.painted and v.painted[0] == v.frame.serial
                  and v.frame.width == v._width() and not v.waiting, timeout=22)
        requests = self.requests[before:]
        self.assertEqual(len(requests), 2)  # immediate draw, then stock tool settlement
        self.assertTrue(all({t['function']['name'] for t in r['tools']} == {'render_widget'} for r in requests))
        self.assertIn('using pi-openui', str(requests[0]['messages'][-1]))
        self.assertNotIn('This draft stays here', str(requests))
        self.assertFalse(v.spinner.get_visible() or v.spinner.get_spinning())
        self.assert_visual_icon('Show text', TEXT_ICON)
        self.assertNotIn('Ready.', frame_text(v.frame))
        self.assertIsNone(v.terminal.get_pty())
        self.assertFalse(v.terminal.get_input_enabled())
        self.assertEqual(v.terminal.get_scrollback_lines(), 0)
        return v

    def click_hit(self, label):
        v = self.visual
        frame = v.frame
        hit = next(t for t in frame.hits if t.label == label)
        control = self.actionable(v.controls[hit.id])
        if os.environ.get('KID_GTK_KEYS') == '1' and label == 'Compare':
            self.pointer_click(control)
        else:
            control.emit('clicked')
        self.wait(lambda: v.frame is not frame and not v.waiting and v.painted and v.painted[0] == v.frame.serial)

    def pointer_click(self, control):
        # Only used on the explicitly selected disposable X11 display. Send a
        # real pointer click to check the terminal overlay, not the GTK signal.
        import ctypes as ffi
        import gi
        gi.require_version('GdkX11', '4.0')
        from gi.repository import Gdk, GdkX11
        self.assertIsInstance(Gdk.Display.get_default(), GdkX11.X11Display)
        x11, xtst = ffi.CDLL('libX11.so.6'), ffi.CDLL('libXtst.so.6')
        display, window, integer = ffi.c_void_p, ffi.c_ulong, ffi.c_int
        x11.XOpenDisplay.argtypes, x11.XOpenDisplay.restype = [ffi.c_char_p], display
        x11.XDefaultRootWindow.argtypes, x11.XDefaultRootWindow.restype = [display], window
        x11.XTranslateCoordinates.argtypes = [display, window, window, integer, integer,
                                             ffi.POINTER(integer), ffi.POINTER(integer), ffi.POINTER(window)]
        x11.XSync.argtypes, x11.XCloseDisplay.argtypes = [display, integer], [display]
        xtst.XTestFakeMotionEvent.argtypes = [display, integer, integer, integer, window]
        xtst.XTestFakeButtonEvent.argtypes = [display, ffi.c_uint, integer, window]
        connection = x11.XOpenDisplay(None)
        self.assertTrue(connection)
        self.addCleanup(x11.XCloseDisplay, connection)
        ok, bounds = control.compute_bounds(self.window)
        self.assertTrue(ok)
        surface = self.window.get_surface()
        scale = surface.get_scale_factor()
        x, y = integer(), integer()
        self.assertTrue(x11.XTranslateCoordinates(connection, surface.get_xid(), x11.XDefaultRootWindow(connection),
                                                  int((bounds.get_x() + bounds.get_width()/2) * scale),
                                                  int((bounds.get_y() + bounds.get_height()/2) * scale),
                                                  ffi.byref(x), ffi.byref(y), ffi.byref(window())))
        xtst.XTestFakeMotionEvent(connection, -1, x, y, 0)
        for down in (1, 0):
            xtst.XTestFakeButtonEvent(connection, 1, down, 0)
        x11.XSync(connection, 0)

    def test_visual_switch_local_actions_and_original_pi_history(self):
        c, v = self.prepare_visual()
        original, choices, pid, turn = content(c), c.choice_labels, c.pid, c.displayed
        self.render_visual()
        self.assertTrue(c.answer_action.button.get_mapped())
        self.assertIsNone(c.answer_action.player)
        self.assertFalse(c.answer.get_visible())
        self.assertFalse(c.picture_area.get_visible())
        self.assertTrue(c.references.get_visible())
        self.assertTrue(c.answer_note.get_visible())
        self.assertEqual(c.entry.get_text(), 'This draft stays here')
        self.assertEqual(c.choice_labels, choices)
        self.assertIs(c.answer_area.get_next_sibling(), c.explore_group)
        self.assertEqual(c.pid, pid)
        after_conversion = len(self.requests)
        self.click_hit('Day 3')
        self.assertIn('tall on day 3.', frame_words(v.frame))
        self.click_hit('Compare')
        self.click_hit('Which gap had more growth?')
        self.assertIn('Day 2 to day 3.', frame_text(v.frame))
        v.action.emit('clicked')
        self.assertTrue(c.answer_action.button.get_visible())
        self.assertTrue(c.picture_area.get_visible())
        self.assertIs(c.answer_area.get_next_sibling(), c.explore_group)
        self.assertIsNone(c.answer_action.player)
        self.assertEqual(content(c), original)
        self.assert_visual_icon('Show visual')
        v.action.emit('clicked')
        self.wait(lambda: v.widget.get_mapped() and not v.waiting)
        self.assert_visual_icon('Show text', TEXT_ICON)
        self.assertIn('Day 2 to day 3.', frame_text(v.frame))
        self.assertEqual(len(self.requests), after_conversion)
        self.fail_followup = True
        c.submit_callback(FOLLOW, from_choice=True)
        self.wait(lambda: not c.busy)
        self.assertEqual(c.pid, pid)
        self.assertIs(c.displayed, turn)
        self.assert_visual_icon('Show visual')
        tail = self.requests[-1]
        self.assertEqual({t['function']['name'] for t in tail['tools']}, set(ROLES['learn-tutor']))
        history = [m for m in tail['messages'] if m['role'] != 'system']
        self.assertIn(QUESTION, str(history))
        self.assertNotIn('render_widget', str(history))
        self.assertNotIn('"question":', str(history))
        self.assertEqual(c.entry.get_text(), 'This draft stays here')
        self.fail_followup = False
        c.submit_callback(FOLLOW, from_choice=True)
        self.wait(lambda: c.displayed is not turn and not c.busy)
        self.assertEqual(content(c), f'{FOLLOW}\n\n{FOLLOW_BODY}')
        self.assertIsNone(v.frame)
        self.render_visual()  # plain prose, with no measurements or numbered steps
        self.assertIn('Measuring a seedling', frame_words(v.frame))
        self.click_hit('Where do I start?')
        self.assertIn('straight up to the tip.', frame_words(v.frame))
        self.assertEqual(c.pid, pid)

    def test_visual_read_aloud_preserves_playback_and_speaks_original(self):
        c, v = self.prepare_visual()
        action = c.answer_action
        jobs, players = [], []
        ready = Event()
        ready.set()
        pcm = b'\x01\x02' * (read_aloud.speech.FRAME_BYTES // 2)
        original = 'Seedling height.\nThe heights on days 1, 2 and 3 were 2, 4 and 7 cm. This is one plant, not a rule.'

        def stream(_voice, body, cancel, on_pcm):
            job = SimpleNamespace(body=body, cancel=cancel, start=Event())
            jobs.append(job)
            while not job.start.wait(.02):
                if cancel.is_set():
                    return False
            on_pcm(pcm)
            on_pcm(pcm)
            cancel.wait(20)
            return False

        class Player:
            def __init__(self, _gst, _recording):
                self.closed = False
                players.append(self)

            def play(self): pass
            def poll(self): return False
            def close(self): self.closed = True

        self.scope.enter_context(patch.object(read_aloud.speech, 'stream', stream))
        self.scope.enter_context(patch.object(read_aloud, 'StreamPlayer', Player))
        self.scope.enter_context(patch.object(read_aloud, 'registry', SimpleNamespace(ready=ready, gst=object())))
        self.addCleanup(action.invalidate)

        self.actionable(action.button).emit('clicked')  # start in text mode
        self.wait(lambda: len(jobs) == 1)
        self.assertEqual(jobs[0].body, original)
        jobs[0].start.set()
        self.wait(lambda: action.player is not None)
        playing = action.player
        self.render_visual()
        self.assertIs(action.player, playing)
        self.assertFalse(jobs[0].cancel.is_set())
        self.assertFalse(playing.closed)
        self.assertEqual(action.button.get_tooltip_text(), 'Stop reading')
        self.actionable(action.button).emit('clicked')  # stop from the visual
        self.wait(lambda: action.job is None)
        self.assertTrue(playing.closed)
        self.assertTrue(jobs[0].cancel.is_set())
        after_conversion = len(self.requests)

        self.click_hit('Compare')  # display text different from the original answer
        self.actionable(action.button).emit('clicked')  # start from the visual
        self.wait(lambda: len(jobs) == 2)
        self.assertEqual(jobs[1].body, original)
        self.assertEqual(action.button.get_tooltip_text(), 'Cancel preparation')
        v.action.emit('clicked')  # keep preparing while returning to text
        self.assertFalse(v.mode)
        self.assertFalse(jobs[1].cancel.is_set())
        self.assertTrue(action.feedback.get_visible())
        jobs[1].start.set()
        self.wait(lambda: action.player is not None)
        playing = action.player
        v.action.emit('clicked')  # reopening the visual doesn't restart speech
        self.assertTrue(v.mode)
        self.assertIs(action.player, playing)
        self.assertFalse(playing.closed)
        self.assertEqual(len(players), 2)
        self.assertEqual(len(self.requests), after_conversion)
        self.actionable(action.button).emit('clicked')
        self.wait(lambda: action.job is None)

    def test_visual_failed_draw_keeps_text_and_retries_only_on_tap(self):
        c, v = self.prepare_visual()
        original, pid, before = content(c), c.pid, len(self.requests)
        self.fail_visual = True
        self.actionable(v.action).emit('clicked')
        self.wait(lambda: v.action.get_tooltip_text() == 'Try visual again')
        self.assertFalse(v.spinner.get_visible() or v.spinner.get_spinning())
        self.assert_visual_icon('Try visual again')
        self.assertEqual(len(self.requests), before + 1)
        self.assertEqual(content(c), original)
        self.assertEqual(c.pid, pid)
        self.assertIsNone(v.frame)
        self.assertEqual(v.feedback.get_label(), 'Could not make this visual.')
        self.fail_visual = False
        with patch('kid_agent.learn.visual.Viewer', side_effect=FileNotFoundError('fixture')), self.assertLogs(
                'kid_agent.learn.visual', level='WARNING') as logs:
            self.actionable(v.action).emit('clicked')
            self.wait(lambda: v.running is None and 'local viewer' in v.feedback.get_label())
        self.assertEqual(content(c), original)
        self.assertIn('FileNotFoundError', logs.output[0])
        self.assertNotIn('fixture', logs.output[0])
        self.render_visual()
        self.assertEqual(c.pid, pid)

    def test_visual_layout_light_dark_and_keyboard(self):
        c, v = self.prepare_visual()
        self.render_visual()
        expected = len(self.requests)
        for width, height in [(875, 690), (875, 510), (590, 690), (320, 405)]:
            if (width, height) == (320, 405):
                s = Gtk.Settings.get_default()
                old = s.get_property('gtk-font-name')
                self.addCleanup(s.set_property, 'gtk-font-name', old)
                s.set_property('gtk-font-name', 'Sans 16')
            self.client_size(width, height)
            # Wait for after allocation/reflow, not the old frame at the previous width.
            self.wait(lambda: v.painted and v.painted[:3] == (v.frame.serial, v.terminal.get_char_width(),
                                                             v.terminal.get_char_height())
                      and v.frame.width == v._width() and not v.waiting)
            self.assertGreaterEqual(v.terminal.get_row_count(), len(v.frame.rows))
            self.assertGreater(c.answer_scroll.get_height(), 30)
            self.assertFalse(c.picture_area.get_visible())
            self.assertEqual(c.question_header.get_orientation(), Gtk.Orientation.VERTICAL if width <= 630 else Gtk.Orientation.HORIZONTAL)
            self.assertEqual(len(self.requests), expected)
        manager = Adw.StyleManager.get_default()
        old_scheme = manager.get_color_scheme()
        self.addCleanup(manager.set_color_scheme, old_scheme)
        for mode in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            manager.set_color_scheme(mode)
            self.wait(lambda: v.painted and v.painted[-1] == v.colors)
            self.assertIn('7cm', frame_text(v.frame))
        if os.environ.get('KID_GTK_KEYS') == '1':
            press = native_keys(self)
            current = v.frame
            control = next(v.controls[t.id] for t in current.hits if t.label == 'Compare')
            self.assertEqual(control.get_accessible_role(), Gtk.AccessibleRole.TAB)
            control.grab_focus()
            press('Return')
            self.wait(lambda: v.frame is not current and v.painted[0] == v.frame.serial
                      and 'Which gap' in frame_words(v.frame))
            press('Escape')
            self.wait(lambda: not v.mode)
            self.assertIs(self.window.get_focus(), v.action)
            self.assertEqual(len(self.requests), expected)

    def test_cancel_navigation_replacement_and_stale_publication(self):
        c, v = self.prepare_visual()
        original = content(c)
        model = self.window.preferences.tutor
        pid = c.pid
        self.fail_followup = True
        for phase, stop in [('start', lambda: v.cancel.emit('clicked')),
                            ('start', lambda: c.stack.set_visible_child_name('pi')),
                            ('model', lambda: self.window.stack.set_visible_child_name('play')),
                            ('model', lambda: c.submit_callback(FOLLOW, from_choice=True)),
                            ('start', lambda: self.window.set_preferences(Preferences(tutor=''))),
                            ('start', lambda: c.show_local('Ask a trusted adult.'))]:
            with self.subTest(phase=phase, action=stop):
                self.hold_visual = Event()
                before = len(self.requests)
                self.actionable(v.action).emit('clicked')
                job = v.job
                self.assertIsNotNone(job)
                try:
                    if phase == 'model':
                        self.wait(lambda: len(self.requests) > before)
                    stop()
                    self.assertTrue(job.cancel.is_set())
                    self.assertFalse(v.spinner.get_visible() or v.spinner.get_spinning())
                    self.assertFalse(v._result(job, Frame(1, 30, (), ())))
                    self.assertFalse(v.mode)
                finally:
                    self.hold_visual.set()
                self.wait(lambda: v.running is None and not c.busy)
                self.assertEqual(c.pid, pid)
                self.window.stack.set_visible_child_name('learn')
                c.stack.set_visible_child_name('answer')
                if self.window.preferences.tutor == '':
                    self.window.set_preferences(Preferences(tutor=model))
                if c.displayed is not None and c.displayed.question:
                    self.assertEqual(content(c), original)
        self.assertFalse(v.action.get_visible())
        self.assertIn('trusted adult', content(c))
        self.assertIsNone(v.frame)

    def test_visual_revoke_reset_and_close_just_before_publication(self):
        c, v = self.prepare_visual()
        for action in (self.window.learn.reset, self.window.learn.close):
            if c.displayed is None:
                self.send(QUESTION)
                self.wait(lambda: c.displayed and v.action.get_mapped())
            exchange = []
            with patch.object(v, '_post', side_effect=lambda job, frame: exchange.append((job, frame))):
                self.actionable(v.action).emit('clicked')
                self.wait(lambda: exchange, timeout=30)
                job, frame = exchange[0]
                self.assertIsNotNone(frame)
                self.assertFalse(v.mode)
                action()
                self.assertTrue(job.cancel.is_set())
                self.assertFalse(v._result(job, frame))
                self.wait(lambda: v.running is None)
                self.assertFalse(v.mode)
                self.assertIsNone(v.frame)


def preview():
    case = VisualAcceptance('test_visual_switch_local_actions_and_original_pi_history')
    case.setUp()
    try:
        case.prepare_visual()
        case.render_visual()
        case.window.set_title('Kid Agent — visual preview')
        print('READY', flush=True)
        loop = GLib.MainLoop()
        case.window.connect('close-request', lambda *_: loop.quit() or False)
        loop.run()
    finally:
        case.doCleanups()


if __name__ == '__main__':
    if '--preview' in sys.argv:
        preview()
    else:
        cases = [name for name in dir(VisualAcceptance) if name.startswith('test_visual_') or name.startswith('test_cancel_navigation')]
        result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(VisualAcceptance(name) for name in cases))
        sys.exit(not result.wasSuccessful())
