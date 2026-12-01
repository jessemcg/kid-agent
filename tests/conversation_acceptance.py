"""Deterministic GTK + Pi conversation checks on the existing local desktop bus."""
from contextlib import ExitStack
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

import gi
from kid_agent.__main__ import modules
from kid_agent.settings import Preferences
from tests.local_provider import MODEL, PLAIN_MODEL, provider

modules()
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import GdkPixbuf, Gio, GLib, Gtk, Vte
from kid_agent.learn.turn import Evidence
from kid_agent.ui import conversation as ui, learn as learn_ui
from kid_agent.ui.window import App

SAMPLE = 'Fixture thinking sample.'
QUESTION = 'Why does the Moon change shape?'
FOLLOW_UP = 'What about a crescent?'
LAST = 'The last readable line.'
LONG_ANSWER = '\n\n'.join(['A crescent is the part of the lit side we see. ' * 3] * 34 + [LAST])


def content(conv):
    buf = conv.answer.get_buffer()
    return buf.get_text(*buf.get_bounds(), False)


def pixbuf(width, height):
    image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
    image.fill(0x507db4ff)
    return image


class ConversationAcceptance(unittest.TestCase):
    def setUp(self):
        self.scope = ExitStack()
        self.addCleanup(self.scope.close)
        temp = Path(self.scope.enter_context(TemporaryDirectory(prefix='ka-conv-')))
        self.scope.enter_context(patch.dict(os.environ, {k: str(temp / v) for k, v in [
            ('HOME', 'home'), ('XDG_CONFIG_HOME', 'conf'), ('XDG_DATA_HOME', 'data'),
            ('XDG_CACHE_HOME', 'cache'), ('XDG_STATE_HOME', 'state')]}))
        (temp / 'home').mkdir()
        self.app = App()
        self.app.set_application_id(f'com.mcglaw.KidAgent.Fixture{uuid4().hex}')
        self.app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        self.app.register()
        self.app.activate()
        self.window = self.app.get_active_window()
        self.window.set_title('Kid Agent — conversation fixture')
        self.scope.callback(self.window.quit)
        self.learn = self.window.learn.conversation
        self.wait(self.learn.widget.get_mapped)

    def wait(self, condition, message=None, timeout=22):
        context = GLib.MainContext.default()
        end = monotonic() + timeout
        while monotonic() < end:
            while context.pending():
                context.iteration(False)
            if condition():
                return
            sleep(.01)
        self.fail(message or self.learn.status.get_label() or 'GTK condition timed out')

    def fixture(self, reply, model=MODEL, **options):
        source, requests = self.scope.enter_context(provider(reply, **options))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        self.window.preferences = Preferences(online=True, tavily=True, tutor=model, eligible_models=(model,),
                                              tutor_thinking='medium' if model == MODEL else 'off')
        return requests

    def send(self, question):
        self.learn.entry.set_text(question)
        self.learn.send()
        self.assertEqual(self.learn.stack.get_visible_child_name(), 'pi')
        self.assertTrue(self.learn.spinner.get_spinning())
        self.assertFalse(self.learn.entry.get_sensitive())

    def test_real_pi_reasoning_latest_answer_late_photo_and_stop(self):
        def reply(body, seq):
            if seq == 1:
                return '', [('search_topic', {'query': 'lunar phases'})]
            return {2: ('# 🌙 Moon phases\n**Sunlight** reaches half the Moon [1].', []),
                    3: (LONG_ANSWER + ' [9]', []), 4: ('', [])}.get(seq, ('Do not publish after Stop.', []))

        requests = self.fixture(reply, reasoning=True, reasoning_sample=SAMPLE, reasoning_delay=1.15)
        self.scope.enter_context(patch.object(learn_ui, 'Evidence', lambda enabled, question: Evidence(enabled, question, lambda _: [
            {'title': 'Fixture Moon source', 'url': 'https://example.org/moon', 'snippet': 'Sunlight reaches half the Moon.'}])))
        fetch_started, release, fetched = Event(), Event(), Event()
        def fetch(_):
            fetch_started.set()
            release.wait(20)
            return pixbuf(440, 210)
        self.scope.enter_context(patch.object(learn_ui, 'fetch', fetch))
        self.scope.callback(release.set)
        c = self.learn
        show = c.show_picture
        def observed(*args):
            show(*args)
            fetched.set()
        self.scope.enter_context(patch.object(c, 'show_picture', observed))

        self.send(QUESTION)
        self.wait(lambda: c.terminal and SAMPLE in (c.terminal.get_text_format(Vte.Format.TEXT) or ''))
        self.assertFalse(c.terminal.get_input_enabled())
        self.assertGreater(c.terminal.get_row_count(), 8)
        self.assertTrue(c.spinner.get_spinning())
        self.assertNotIn(SAMPLE, content(c))
        self.wait(lambda: '🌙 Moon phases' in content(c) and fetch_started.is_set())
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertEqual(c.send_button.get_label(), 'Ask more')
        self.assertTrue(content(c).startswith(QUESTION))
        self.assertNotIn('[1]', content(c))
        self.assertNotIn('Fixture Moon source', content(c))
        self.assertEqual(c.answer.create_pango_layout('🌙🚀').get_unknown_glyphs_count(), 0)
        c.references.popup()
        label = c.reference_list.get_first_child()
        self.wait(lambda: label.get_mapped() and label.get_width() >= 240,
                  'Reference text should have a readable allocated width in the open popup')
        self.assertIn('https://example.org/moon', label.get_label())
        self.assertTrue(label.get_selectable())
        self.assertFalse(label.get_selection_bounds()[0])
        c.references.popdown()
        self.assertNotIn(SAMPLE, content(c))
        self.assertEqual(c.picture_area.get_first_child().get_label(), 'Looking for a picture…')
        c.entry.set_text('A draft')
        pid = c.pid
        c.stack.set_visible_child_name('pi')
        c.stack.set_visible_child_name('answer')
        self.assertEqual((c.entry.get_text(), len(requests), c.pid), ('A draft', 2, pid))
        self.send(FOLLOW_UP)
        self.wait(lambda: LAST in content(c))
        self.assertFalse(c.choices.get_visible(), 'A no-source answer should not offer a retry button')
        self.assertEqual(c.pid, pid)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0]['reasoning_effort'], 'medium')
        self.assertTrue(any(QUESTION in str(m['content']) for m in requests[2]['messages']))
        self.assertTrue(content(c).startswith(FOLLOW_UP))
        for old in (QUESTION, 'Moon phases', 'Fixture Moon source', '[9]', SAMPLE):
            self.assertNotIn(old, content(c))
        self.assertEqual(c.picture_area.get_first_child().get_label(), 'No suitable picture found')
        scroll = c.answer_scroll.get_vadjustment()
        def at_new_card():
            ok, bounds = c.card.compute_bounds(c.reading)
            return ok and abs(scroll.get_value() - bounds.get_y()) < 1
        self.wait(at_new_card, 'The new card must open at the question, not the end')
        # Deliver A's photo only after B has already published and a reader switched tabs.
        c.stack.set_visible_child_name('pi')
        release.set()
        self.wait(fetched.is_set)
        self.assertFalse(c.references.get_visible())
        self.assertEqual(c.stack.get_visible_child_name(), 'pi')
        self.assertEqual(c.picture_area.get_first_child().get_label(), 'No suitable picture found')
        c.stack.set_visible_child_name('answer')
        self.assert_long_layout()

        self.send('A follow-up whose reply is incomplete')
        self.wait(lambda: not c.busy)
        self.assertIn('did not return a complete answer', c.status.get_label())
        self.assertEqual(c.entry.get_text(), 'A follow-up whose reply is incomplete')
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertIn(LAST, content(c))
        self.assertFalse(c.spinner.get_spinning())

        self.send('A request to stop')
        self.wait(lambda: len(requests) == 5)
        c.stop()
        self.wait(lambda: not c.busy)
        self.assertIn('Stopped', c.status.get_label())
        self.assertEqual(c.entry.get_text(), 'A request to stop')
        self.assertIn(LAST, content(c))
        self.assertEqual(len(requests), 5)

    def assert_long_layout(self):
        c = self.learn
        self.wait(lambda: c.answer.get_mapped() and c.answer.get_height() > 500)
        adjustment = c.answer_scroll.get_vadjustment()
        internal = c.answer.get_vadjustment()
        self.wait(lambda: internal.get_page_size() >= internal.get_upper())
        self.assertGreater(adjustment.get_upper(), adjustment.get_page_size() * 2)
        self.assertTrue(c.entry.get_mapped())
        self.assertTrue(c.buttons.get_mapped())
        adjustment.set_value(adjustment.get_upper())
        self.assertAlmostEqual(adjustment.get_value(), adjustment.get_upper() - adjustment.get_page_size())
        bottom = c.answer.get_line_yrange(c.answer.get_buffer().get_end_iter())
        self.assertAlmostEqual(sum(bottom) + c.answer.get_top_margin() + c.answer.get_bottom_margin(),
                               c.answer.get_height(), delta=2)
        self.assertTrue(c.entry.get_mapped())
        # Restyle this process only; a new font changes width-for-height and must refit the reader.
        settings = Gtk.Settings.get_default()
        font = settings.props.gtk_font_name
        try:
            original = c.answer.get_height()
            settings.props.gtk_font_name = 'Sans 22'
            self.wait(lambda: c.answer.get_height() > original and internal.get_page_size() >= internal.get_upper())
            enlarged = c.answer.get_height()
        finally:
            settings.props.gtk_font_name = font
        self.wait(lambda: c.answer.get_height() < enlarged and internal.get_page_size() >= internal.get_upper(),
                  'The answer must shrink after the original font is restored')

    def test_plain_model_and_stop_or_reset_during_render(self):
        requests = self.fixture(lambda *_: ('A short formatted reply.', []), model=PLAIN_MODEL,
                                reasoning=True, reasoning_sample=SAMPLE)
        real_parts = ui.parts
        started, release, displayed = Event(), Event(), Event()
        def paused(*args):
            started.set()
            release.wait(17)
            return real_parts(*args)
        def observe_display(prepare, callback):
            def delivered(*args):
                callback(*args)
                if started.is_set():
                    displayed.set()
            plain_background(prepare, delivered)
        plain_background = ui.background
        self.scope.callback(release.set)
        c = self.learn
        self.send('A short question?')
        self.wait(lambda: 'A short formatted reply.' in content(c))
        self.assertNotIn(SAMPLE, c.terminal.get_text_format(Vte.Format.TEXT) or '')
        self.assertNotIn('reasoning_effort', requests[0])
        adj = c.answer_scroll.get_vadjustment()
        self.wait(lambda: adj.get_page_size() > 0 and adj.get_upper() == adj.get_page_size())
        old_turn = c.displayed
        for action in (c.stop, self.window.learn.reset):
            started.clear()
            release.clear()
            displayed.clear()
            with patch.object(ui, 'parts', paused), patch.object(ui, 'background', observe_display):
                self.send('Do not publish this draft')
                self.wait(started.is_set)
                self.assertIsNone(c.current)
                self.assertEqual(c.status.get_label(), 'Putting the answer together…')
                self.assertTrue(c.spinner.get_spinning())
                action()
                self.assertFalse(c.spinner.get_spinning())
                release.set()
                self.wait(displayed.is_set)
            if action == c.stop:
                self.assertIs(c.displayed, old_turn)
                self.assertEqual(c.entry.get_text(), 'Do not publish this draft')
            else:
                self.assertIsNone(c.displayed)
                self.assertNotIn('short formatted reply', content(c))
                self.assertEqual(c.entry.get_text(), '')
        self.assertEqual(len(requests), 3)

    def test_refused_start_unknown_rejection_and_render_failure(self):
        c = self.learn
        c.entry.set_text(QUESTION)
        c.send()
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(c.entry.get_text(), QUESTION)
        self.window.preferences = Preferences(online=True, tutor=MODEL, eligible_models=(MODEL,))
        with patch.object(ui, 'Bridge', side_effect=OSError('not installed')):
            self.send(QUESTION)
            self.wait(lambda: not c.busy)
        self.assertIn('could not start', c.status.get_label())
        self.assertEqual(c.entry.get_text(), QUESTION)
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertIsNone(c.displayed)

        c.show_local('The previous readable reply.')
        for kind, note in [('unknown', 'Delivery is uncertain'), ('rejected', 'did not accept'), ('completed', 'could not be displayed')]:
            class FakeBridge:
                def submit(self, *args):
                    pass
                def close(self):
                    pass
            c.bridge = FakeBridge()
            c.ready = True
            self.send(QUESTION)
            with patch.object(ui, 'parts', side_effect=ValueError('fixture renderer failure')):
                c._event(c.epoch, kind, *c.current[:2], 'reply')
                self.wait(lambda: not c.busy)
            self.assertIn(note, c.status.get_label())
            self.assertEqual(c.stack.get_visible_child_name(), 'answer')
            self.assertEqual(c.entry.get_text(), QUESTION)
            self.assertEqual(content(c), 'The previous readable reply.')
            self.assertFalse(c.spinner.get_spinning())

        c.stack.set_visible_child_name('pi')
        scroll = c.answer_scroll.get_vadjustment()
        old_value = scroll.get_value()
        c.show_picture(c.displayed, {'alt': 'A picture', 'credit': 'Credit', 'source': 'Source', 'license': 'License'}, pixbuf(200, 410))
        self.assertEqual(c.stack.get_visible_child_name(), 'pi')
        self.assertEqual(scroll.get_value(), old_value)
        c.entry.set_text('My password is not a real credential')
        c.send()
        self.assertNotIn('password', content(c))
        self.assertIn('was not sent online', content(c))
        self.assertNotIn('previous readable reply', content(c))
        self.assertFalse(c.picture_area.get_visible())
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertFalse(c.spinner.get_spinning())


if __name__ == '__main__':
    unittest.main()
