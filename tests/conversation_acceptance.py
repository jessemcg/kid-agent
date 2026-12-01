"""Deterministic GTK + Pi conversation checks on the existing local desktop bus."""
from contextlib import ExitStack
import os
import json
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
from gi.repository import Adw, GdkPixbuf, Gio, GLib, Gtk, Vte
from kid_agent.learn.turn import Evidence
from kid_agent.ui import conversation as ui, learn as learn_ui
from kid_agent.ui.window import App, Window

SAMPLE = 'Fixture thinking sample.'
QUESTION = 'Why does the Moon change shape?'
FOLLOW_UP = 'What about a crescent?'
LAST = 'The last readable line.'
STARTERS = ('Why does fog hug the ground?', 'What makes raindrops fall?', 'Can a cloud turn into snow?')
FOG_1 = ('How is fog different from a cloud?', 'Does fog need cool air?', 'Where is morning fog common?')
FOG_2 = ('What makes cloud droplets so small?', 'Can fog rise up into the sky?', 'Where can we find clouds at ground level?')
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
        self.open_window()

    def open_window(self):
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
        self.window.set_preferences(Preferences(online=True, tavily=True, tutor=model, eligible_models=(model,),
                                                tutor_thinking='medium' if model == MODEL else 'off'))
        return requests

    def send(self, question):
        self.learn.entry.set_text(question)
        self.learn.send()
        self.assertEqual(self.learn.stack.get_visible_child_name(), 'pi')
        self.assertTrue(self.learn.spinner.get_spinning())
        self.assertFalse(self.learn.entry.get_sensitive())

    def test_real_pi_reasoning_latest_answer_and_late_photo(self):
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
        self.assertEqual(c.send_button.get_label(), 'Ask')
        self.assertIsNone(c.stop_button)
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
        choices = c.choice_labels
        self.assertEqual(len(choices), 3)
        self.assertNotIn('Retry', ' '.join(choices))
        self.assertTrue(any('Moon' in q or 'crescent' in q for q in choices))
        self.assertEqual(c.pid, pid)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[0]['reasoning_effort'], 'medium')
        self.assertTrue(any(QUESTION in str(m['content']) for m in requests[2]['messages']))
        self.assertTrue(content(c).startswith(FOLLOW_UP))
        for old in (QUESTION, 'Moon phases', 'Fixture Moon source', '[9]', SAMPLE):
            self.assertNotIn(old, content(c))
        self.assertFalse(c.picture_area.get_visible())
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
        self.assertFalse(c.picture_area.get_visible())
        c.stack.set_visible_child_name('answer')
        self.assert_long_layout()

        self.send('A follow-up whose reply is incomplete')
        self.wait(lambda: not c.busy)
        self.assertIn('did not return a complete answer', c.status.get_label())
        self.assertEqual(c.entry.get_text(), 'A follow-up whose reply is incomplete')
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertIn(LAST, content(c))
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(c.choice_labels, choices)
        self.assertEqual(len(requests), 4)

    def assert_long_layout(self):
        c = self.learn
        self.wait(lambda: c.answer.get_mapped() and c.answer.get_height() > 500)
        adjustment = c.answer_scroll.get_vadjustment()
        internal = c.answer.get_vadjustment()
        self.wait(lambda: internal.get_page_size() >= internal.get_upper())
        self.assertGreater(adjustment.get_upper(), adjustment.get_page_size() * 2)
        self.assertTrue(c.entry.get_mapped())
        self.assertTrue(c.composer.get_mapped())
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

    def test_plain_model_and_reset_during_render(self):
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
        with patch.object(ui, 'parts', paused), patch.object(ui, 'background', observe_display):
            self.send('Do not publish this draft')
            self.wait(started.is_set)
            self.assertIsNone(c.current)
            self.assertEqual(c.status.get_label(), 'Putting the answer together…')
            self.assertTrue(c.spinner.get_spinning())
            c.reset_button.emit('clicked')
            self.assertIsNone(self.window.get_visible_dialog())
            self.assertFalse(c.busy)
            self.assertFalse(c.spinner.get_spinning())
            c.entry.grab_focus()
            focus = self.window.get_focus()
            release.set()
            self.wait(displayed.is_set)
            self.assertIs(self.window.get_focus(), focus)
        self.assertIsNone(c.displayed)
        self.assertNotIn('short formatted reply', content(c))
        self.assertEqual(c.entry.get_text(), '')
        self.wait(lambda: self.window.learn.running is None)
        self.assertEqual(len(requests), 3)
        self.assertFalse(requests[-1].get('tools'))
        self.assertEqual(len(c.choice_labels), 3)

    def test_tap_explore_immediate_reset_and_one_request_per_turn(self):
        received, release = Event(), Event()
        self.scope.callback(release.set)
        roles = []

        def reply(body, _seq):
            if not body.get('tools'):
                roles.append('starters')
                return (json.dumps(STARTERS) if roles.count('starters') == 1 else '{bad json'), []
            roles.append('answer')
            i = roles.count('answer')
            if i == 3:
                received.set()
                release.wait(10)
            next_questions = FOG_1 if i == 1 else FOG_2
            return f'Fog explanation number {i}.\n\n## Explore next\n' + '\n'.join('- ' + q for q in next_questions), []

        requests = self.fixture(reply, reasoning=True)
        self.scope.enter_context(patch.object(learn_ui, 'fetch', return_value=pixbuf(440, 210)))
        self.window.preferences.save()  # only into the fixture's XDG config
        self.window.quit()
        self.open_window()
        w, c = self.window, self.learn
        self.assertTrue(c.entry.get_sensitive())
        self.assertTrue(c.finding.get_visible())
        self.assertFalse(c.answer_area.get_visible())
        self.assertTrue(c.reset_button.get_mapped())
        self.assertIs(c.reset_button.get_parent(), c.tabs.get_parent())
        c.reset_button.emit('clicked')
        c.reset_button.emit('clicked')
        self.assertIsNone(w.get_visible_dialog())
        self.wait(lambda: c.choice_labels == STARTERS)
        self.assertEqual(roles, ['starters'])
        self.assertIsNone(c.terminal)
        self.assertFalse(c.spinner.get_spinning())
        for page in ('play', 'create', 'learn'):
            w.stack.set_visible_child_name(page)
            self.wait(lambda: c.reset_button.get_mapped() == (page == 'learn'))
        c.stack.set_visible_child_name('pi')
        c.stack.set_visible_child_name('answer')
        self.assertEqual(c.choice_labels, STARTERS)
        self.assertEqual(roles, ['starters'])

        def tap_twice():
            pill = c.choices.get_first_child().get_child()
            pill.emit('clicked')
            pill.emit('clicked')
            self.assertTrue(c.busy)
            self.assertTrue(c.active.from_choice)
            self.assertTrue(c.reset_button.get_mapped())
            self.assertFalse(c.entry.get_sensitive())
            self.assertNotIn('Explore next', content(c))

        tap_twice()
        self.wait(lambda: c.choice_labels == FOG_1 and c.references.get_visible())
        self.assertIn('Mar Mkrtchyan', c.reference_list.get_last_child().get_label())
        pid = c.pid
        self.assertTrue(content(c).startswith(STARTERS[0] + '\n\nFog explanation number 1.'))
        self.assertEqual(roles, ['starters', 'answer'])
        self.assertEqual(c.entry.get_text(), '')
        c.entry.set_text('An unrelated draft')
        tap_twice()
        self.wait(lambda: c.choice_labels == FOG_2)
        self.assertEqual(c.pid, pid)
        self.assertTrue(content(c).startswith(FOG_1[0] + '\n\nFog explanation number 2.'))
        self.assertEqual(c.entry.get_text(), 'An unrelated draft')
        self.assertEqual(roles, ['starters', 'answer', 'answer'])
        for index, prompt in ((1, STARTERS[0]), (2, FOG_1[0])):
            self.assertEqual(requests[index]['reasoning_effort'], 'medium')
            self.assertEqual(requests[index]['messages'][-1]['content'], [{'type': 'text', 'text': prompt}])
            self.assertNotIn('Themes:', str(requests[index]['messages']))
            self.assertNotIn('An unrelated draft', str(requests[index]['messages']))
        self.assertIn('Fog explanation number 1.', str(requests[2]['messages']))
        self.assertIn(requests[0].get('reasoning_effort'), (None, 'off', 'none'))
        self.assertEqual(w.preferences.tutor_thinking, 'medium')

        release.clear()
        received.clear()
        c.entry.set_text('    ')
        c.send_button.emit('clicked')
        self.assertFalse(c.busy)
        c.entry.set_text('  Why do lakes form fog?  ')
        c.entry.emit('activate')
        self.wait(received.is_set)
        self.assertEqual(c.active.question, 'Why do lakes form fog?')
        self.assertFalse(c.active.from_choice)
        c.entry.set_text('A different draft to discard')
        c.reset_button.emit('clicked')
        self.assertIsNone(w.get_visible_dialog())
        self.assertFalse(c.busy)
        self.assertIsNone(c.pid)
        self.assertFalse(c.answer_area.get_visible())
        self.assertEqual(c.entry.get_text(), '')
        release.set()
        self.wait(lambda: len(c.choice_labels) == 3)
        self.assertFalse(set(STARTERS) & set(c.choice_labels))
        self.assertEqual(roles, ['starters', 'answer', 'answer', 'answer', 'starters'])
        self.assertNotIn('Why do lakes form fog?', str(requests[-1]['messages']))
        self.assertNotEqual(requests[-1]['messages'][-1], requests[0]['messages'][-1])

    def test_starter_cancellation_during_startup_and_eligibility_change(self):
        c, w = self.learn, self.window
        requests = self.fixture(lambda *_: ('A plain explanation about fog.', []))
        self.scope.enter_context(patch.object(learn_ui, 'fetch', side_effect=OSError('Fixture image unavailable')))
        entered, release = Event(), Event()
        self.scope.callback(release.set)
        jobs = []

        def pause(model, age, themes, recent, cancel, authorized):
            jobs.append((cancel, authorized))
            entered.set()
            release.wait(12)
            return STARTERS  # simulate a stale callback despite cancellation

        with patch.object(learn_ui, 'generate', pause):
            c.reset_button.emit('clicked')
            self.wait(entered.is_set)
            self.assertTrue(jobs[0][1]())
            self.assertTrue(c.entry.get_sensitive())
            self.assertTrue(c.finding.get_mapped())
            c.entry.set_text('Why does fog drift?')
            c.send_button.emit('clicked')
            self.assertTrue(jobs[0][0].is_set())
            self.wait(lambda: c.displayed is not None and c.picture_area.get_first_child().get_label() == 'The picture couldn’t load.')
            answer_choices = c.choice_labels
            release.set()
            self.wait(lambda: w.learn.running is None)
            self.assertEqual(c.choice_labels, answer_choices)
            self.assertEqual(len(requests), 1)
            self.assertFalse(c.finding.get_visible())

            entered.clear()
            release.clear()
            w.learn.reset()
            self.wait(entered.is_set)
            w.set_preferences(Preferences())
            self.assertTrue(jobs[1][0].is_set())
            self.assertFalse(jobs[1][1]())
            published = c.choice_labels
            self.assertEqual(len(published), 3)
            self.assertFalse(c.finding.get_visible())
            self.assertEqual(len(jobs), 2)
            release.set()
            self.wait(lambda: w.learn.running is None)
            self.assertEqual(c.choice_labels, published)
            self.assertEqual(len(requests), 1)

            entered.clear()
            release.clear()
            w.set_preferences(Preferences(online=True, tutor=MODEL, eligible_models=(MODEL,)))
            w.learn.reset()
            self.wait(entered.is_set)
            c.entry.set_text('A draft while loading')
            c.reset_button.emit('clicked')
            self.assertIsNone(w.get_visible_dialog())
            self.assertTrue(jobs[2][0].is_set())
            self.assertEqual(c.entry.get_text(), '')
            self.assertEqual(len(jobs), 3)  # replacement doesn't start until the old job exits
            release.set()
            self.wait(lambda: len(jobs) == 4)
            self.wait(lambda: w.learn.running is None)
            release.clear()
            entered.clear()
            w.learn.reset()
            self.wait(entered.is_set)
            w.quit()
            self.assertTrue(jobs[-1][0].is_set())
            release.set()
            self.wait(lambda: w.learn.running is None)
            self.assertEqual(c.choice_labels, ())
            self.assertEqual(len(requests), 1)

    def test_offline_missing_pi_and_timeout_use_local_starters_without_retry(self):
        w, c = self.window, self.learn
        previous = c.choice_labels
        with patch.object(learn_ui, 'generate') as forbidden:
            w.learn.reset()
            self.assertEqual(len(c.choice_labels), 3)
            self.assertFalse(set(c.choice_labels) & set(previous))
            self.assertFalse(c.finding.get_visible())
            forbidden.assert_not_called()
        w.set_preferences(Preferences(online=True, tutor=MODEL, eligible_models=(MODEL,)))
        for error in (OSError('fixture: Pi missing'), TimeoutError('fixture: Pi slow')):
            with self.subTest(error=error), patch.object(learn_ui, 'generate', side_effect=error) as failed:
                previous = c.choice_labels
                w.learn.reset()
                self.assertTrue(c.finding.get_visible())
                self.assertTrue(c.entry.get_sensitive())
                self.wait(lambda: w.learn.running is None)
                self.assertFalse(c.finding.get_visible())
                self.assertEqual(len(c.choice_labels), 3)
                self.assertFalse(set(c.choice_labels) & set(previous))
                failed.assert_called_once()
                self.assertIsNone(c.terminal)

    @unittest.skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires a desktop without forced window tiling')
    def test_learn_geometry_and_keyboard_action(self):
        original = Window.__init__
        settings = Gtk.Settings.get_default()
        font = settings.props.gtk_font_name
        style = Adw.StyleManager.get_default()
        prior = style.get_color_scheme()
        self.addCleanup(setattr, settings.props, 'gtk_font_name', font)
        self.addCleanup(style.set_color_scheme, prior)
        for width, height, large, compact, dark in ((875, 690, False, False, False), (875, 540, False, True, True),
                                                    (630, 690, False, True, False), (320, 405, True, True, False)):
            with self.subTest(width=width, height=height):
                self.window.quit()
                settings.props.gtk_font_name = 'Sans 16' if large else 'Sans 11'
                style.set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
                def configure(w, app):
                    original(w, app)
                    w.set_default_size(width, height)
                with patch.object(Window, '__init__', configure):
                    self.open_window()
                w, c = self.window, self.learn
                c.set_choices(STARTERS if not large else (STARTERS[0], 'Why are tiny water droplets able to stay in the air for so long?', STARTERS[2]))
                self.wait(lambda: (w.get_width(), w.get_height(), c.compact) == (width, height, compact))
                self.assertIs(c.explore_group.get_parent(), c.reading if compact else c.box)
                self.assertFalse(c.answer_area.get_visible())
                self.assertIs(c.reset_button.get_parent(), c.tabs.get_parent())
                self.assertLessEqual(c.tab_row.measure(Gtk.Orientation.HORIZONTAL, -1).minimum, width - 28)
                tab = c.tabs.compute_bounds(c.tab_row)[1]
                reset = c.reset_button.compute_bounds(c.tab_row)[1]
                self.assertEqual(tab.get_y(), reset.get_y())
                self.assertGreaterEqual(reset.get_x(), tab.get_x() + tab.get_width())
                self.assertLessEqual(reset.get_x() + reset.get_width(), c.tab_row.get_width())
                pills = [c.choices.get_child_at_index(i).get_child() for i in range(3)]
                self.wait(lambda: all(p.get_height() >= 32 for p in pills))
                positions = [p.compute_bounds(c.choices)[1] for p in pills]
                if width == 875 or large:
                    self.assertEqual((len({p.get_y() for p in positions}) > 1), large)
                self.assertEqual(positions[0].get_x(), 0)
                if large:
                    self.assertGreater(pills[1].get_child().get_layout().get_line_count(), 1)
                self.assertGreater(c.entry.get_width(), c.send_button.get_width())
                entry = c.entry.compute_bounds(c.composer)[1]
                ask = c.send_button.compute_bounds(c.composer)[1]
                self.assertEqual(entry.get_y(), ask.get_y())
                self.assertGreater(ask.get_x(), entry.get_x())
                c.entry.set_text('Keep this draft')
                c.show_local(LONG_ANSWER, choices=c.choice_labels, from_choice=True)
                self.wait(lambda: c.answer_scroll.get_vadjustment().get_upper() > 800)
                self.assertEqual(c.explore_shortcut.get_visible(), compact)
                if compact:
                    adj = c.answer_scroll.get_vadjustment()
                    self.wait(lambda: abs(adj.get_value() - c.card.compute_bounds(c.reading)[1].get_y()) < 1)
                    adj.set_value(adj.get_upper())
                    self.assertGreater(adj.get_value(), 0)
                    c.explore_shortcut.emit('clicked')
                    self.assertEqual(adj.get_value(), 0)
                    self.assertIs(w.get_focus(), c.choices.get_first_child().get_child())
                focused = c.choices.get_first_child().get_child()
                w.set_focus_visible(True)
                self.assertTrue(focused.grab_focus())
                self.assertTrue(focused.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)
                self.assertTrue(c.explore_group.child_focus(Gtk.DirectionType.TAB_FORWARD))
                self.assertIs(w.get_focus(), c.choices.get_child_at_index(1).get_child())
                self.assertTrue(focused.grab_focus())
                self.assertTrue(focused.activate())  # same GTK action as a keyboard activation
                self.wait(lambda: 'Parent settings' in c.status.get_label())
                self.assertEqual(c.entry.get_text(), 'Keep this draft')

                c.show_picture(c.displayed, {'alt': 'A fixture photo', 'credit': 'Credit',
                                           'source': 'https://example.org/photo', 'license': 'Public domain'}, pixbuf(400, 210))
                frame = c.picture_area.get_first_child()
                self.wait(lambda: frame.get_width() > 0)
                self.assertEqual((frame.get_width(), frame.get_height()), (215, 215))
                photo_bounds = frame.compute_bounds(w)[1]
                ask_bounds = c.send_button.compute_bounds(w)[1]
                self.assertAlmostEqual(photo_bounds.get_x() + photo_bounds.get_width(),
                                       ask_bounds.get_x() + ask_bounds.get_width(), delta=1)

    def test_refused_start_unknown_rejection_and_render_failure(self):
        c = self.learn
        self.assertFalse(c.answer_area.get_visible())
        before = c.choice_labels
        c.entry.set_text('An unrelated draft')
        c.choices.get_first_child().get_child().emit('clicked')
        self.assertIn('Parent settings', c.status.get_label())
        self.assertEqual(c.entry.get_text(), 'An unrelated draft')
        self.assertEqual(c.choice_labels, before)
        c.entry.set_text(QUESTION)
        c.entry.emit('activate')
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(c.entry.get_text(), QUESTION)
        self.window.set_preferences(Preferences(online=True, tutor=MODEL, eligible_models=(MODEL,)))
        with patch.object(ui, 'Bridge', side_effect=OSError('not installed')):
            self.send(QUESTION)
            self.wait(lambda: not c.busy)
        self.assertIn('could not start', c.status.get_label())
        self.assertEqual(c.entry.get_text(), QUESTION)
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertIsNone(c.displayed)

        c.show_local('The previous readable reply.', choices=FOG_1)
        for kind, note in [('unknown', 'Delivery is uncertain'), ('rejected', 'did not accept'), ('completed', 'could not be displayed')]:
            draft = QUESTION
            class FakeBridge:
                def submit(self, *args, **kwargs):
                    pass
                def close(self):
                    pass
            c.bridge = FakeBridge()
            c.ready = True
            if kind == 'rejected':
                draft = 'Do not replace this unrelated draft'
                c.entry.set_text(draft)
                c.choices.get_first_child().get_child().emit('clicked')
                self.assertEqual(c.active.question, FOG_1[0])
            else:
                self.send(QUESTION)
            with patch.object(ui, 'parts', side_effect=ValueError('fixture renderer failure')):
                c._event(c.epoch, kind, *c.current[:2], 'reply')
                self.wait(lambda: not c.busy)
            self.assertIn(note, c.status.get_label())
            self.assertEqual(c.stack.get_visible_child_name(), 'answer')
            self.assertEqual(c.entry.get_text(), draft)
            self.assertEqual(content(c), 'The previous readable reply.')
            self.assertEqual(c.choice_labels, FOG_1)
            self.assertFalse(c.spinner.get_spinning())

        c.stack.set_visible_child_name('pi')
        scroll = c.answer_scroll.get_vadjustment()
        old_value = scroll.get_value()
        c.show_picture(c.displayed, {'alt': 'A picture', 'credit': 'Credit', 'source': 'Source', 'license': 'License'}, pixbuf(200, 410))
        self.assertEqual(c.stack.get_visible_child_name(), 'pi')
        self.assertEqual(scroll.get_value(), old_value)
        c.entry.set_text('Is the Moon where I should hide my password?')
        c.send()
        self.assertNotIn('password', content(c))
        self.assertIn('was not sent online', content(c))
        self.assertNotIn('previous readable reply', content(c))
        self.assertFalse(c.picture_area.get_visible())
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(len(c.choice_labels), 3)
        self.assertNotIn('Moon', ' '.join(c.choice_labels))


if __name__ == '__main__':
    unittest.main()
