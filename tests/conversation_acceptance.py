"""Deterministic GTK + Pi conversation checks on the existing local desktop bus."""
from contextlib import ExitStack
import os
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

import gi
from kid_agent.__main__ import modules
from kid_agent.settings import Preferences
from tests.local_provider import MODEL, PLAIN_MODEL, provider

modules()
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Vte
from kid_agent.learn import wikimedia as web
from kid_agent.learn.pictures import Picture
from kid_agent.learn.starter_catalog import BANK
from kid_agent.learn.turn import UNCHECKED
from tests.wiki_fixtures import ECLIPSE, PHASE, commons, pages, raster, wiki
from kid_agent.ui import conversation as ui, learn as learn_ui, read_aloud as speech_ui
from kid_agent.ui.game_prompt import GamePrompt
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
    def visible_text(view):
        buf = view.get_buffer()
        return buf.get_text(*buf.get_bounds(), False)
    body = visible_text(conv.answer)
    if conv.answer_action and conv.question_header.get_visible():
        return visible_text(conv.question) + '\n\n' + body
    return body


def native_keys(case):
    """Use real GDK events, only on an explicitly selected disposable X11 display."""
    if os.environ.get('KID_GTK_KEYS') != '1':
        case.skipTest('set KID_GTK_KEYS=1 under Xvfb to exercise native key events')
    import ctypes as c
    display = Gdk.Display.get_default()
    case.assertEqual(display.__gtype__.name, 'GdkX11Display')
    x11, xtst = c.CDLL('libX11.so.6'), c.CDLL('libXtst.so.6')
    x11.XOpenDisplay.argtypes, x11.XOpenDisplay.restype = [c.c_char_p], c.c_void_p
    x11.XCloseDisplay.argtypes = [c.c_void_p]
    x11.XSync.argtypes = [c.c_void_p, c.c_int]
    x11.XKeysymToKeycode.argtypes, x11.XKeysymToKeycode.restype = [c.c_void_p, c.c_ulong], c.c_ubyte
    x11.XStringToKeysym.argtypes, x11.XStringToKeysym.restype = [c.c_char_p], c.c_ulong
    xtst.XTestFakeKeyEvent.argtypes = [c.c_void_p, c.c_uint, c.c_int, c.c_ulong]
    connection = x11.XOpenDisplay(None)
    case.assertTrue(connection)
    case.addCleanup(x11.XCloseDisplay, connection)
    case.wait(case.window.is_active)

    def press(*names):
        codes = [x11.XKeysymToKeycode(connection, x11.XStringToKeysym(name.encode())) for name in names]
        case.assertTrue(all(codes), names)
        for code in codes:
            xtst.XTestFakeKeyEvent(connection, code, True, 0)
        for code in reversed(codes):
            xtst.XTestFakeKeyEvent(connection, code, False, 0)
        x11.XSync(connection, False)

    return press


def descendants(widget):
    child = widget.get_first_child()
    while child:
        yield child
        yield from descendants(child)
        child = child.get_next_sibling()


def picture_fixture(identity, title='A fixture image', size=(440, 210)):
    return Picture({'alt': title, 'title': title + '.png', 'source': f'https://commons.wikimedia.org/wiki/File:{identity}.png',
                    'credit': 'Fixture Artist', 'license': 'CC BY 4.0', 'license_url': 'https://creativecommons.org/licenses/by/4.0/'},
                   pixbuf(*size), frozenset({identity}))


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

    def test_native_answer_tables(self):
        c = self.learn
        turn = c.start('How do foxes stay warm?')
        c.render(turn, 'A comparison:\n\n| Animal | Winter coat |\n| --- | --- |\n'
                 '| **Arctic fox** | A thick coat that keeps the fox warm in the snow. |\n\n'
                 '┌───────┬─────────┐\n│ Place │ Weather │\n├───────┼─────────┤\n'
                 '│ North │ Cold    │\n│ Pole  │         │\n└───────┴─────────┘\n\nAfter the tables.')
        self.wait(lambda: c.displayed is turn)
        grids = [w for w in descendants(c.answer) if w.has_css_class('answer-table')]
        self.assertEqual(len(grids), 2)
        def cell_text(grid, r):
            buf = grid.get_child_at(0, r).get_child().get_buffer()
            return buf.get_text(*buf.get_bounds(), False)
        grids.sort(key=lambda g: cell_text(g, 0))
        self.assertEqual([cell_text(g, 1) for g in grids], ['Arctic fox', 'North Pole'])
        buf = grids[0].get_child_at(0, 1).get_child().get_buffer()
        self.assertTrue(buf.get_start_iter().has_tag(buf.get_tag_table().lookup('strong')))
        self.wait(lambda: all(0 < g.get_width() <= c.answer.get_width() for g in grids))
        self.assertIn('After the tables.', content(c))
        self.assertNotIn('Arctic fox', content(c))  # no duplicate visible source text
        width = grids[0].get_width()
        self.window.set_default_size(self.window.get_width() + 130, self.window.get_height())
        self.wait(lambda: width < grids[0].get_width() <= c.answer.get_width())
        turn = c.start('Show a big table')
        c.render(turn, '| Name | Number |\n| --- | --- |\n' + '| Fox | 42 |\n' * 256)
        self.wait(lambda: c.displayed is turn)
        self.assertTrue(all(g.get_parent() is None for g in grids))
        self.assertFalse(any(w.has_css_class('answer-table') for w in descendants(c.answer)))
        self.assertIn('Fox\t42', content(c))

    def open_window(self):
        self.app.activate()
        self.window = self.app.get_active_window()
        self.window.set_title('Kid Agent — conversation fixture')
        self.scope.callback(self.window.quit)
        self.learn = self.window.learn.conversation
        self.wait(self.learn.widget.get_mapped)

    def client_size(self, width, height):
        # GTK's requested toplevel dimensions can include client decorations
        # (notably on bare X11). Verify the content allocation, then compensate.
        w = self.window
        actual = lambda: (w.get_width(), w.get_height())
        self.wait(lambda: all(actual()))
        if actual() != (width, height):
            requested = w.get_default_size()
            w.set_default_size(*(want + default - measured for want, default, measured in
                                 zip((width, height), requested, actual(), strict=True)))
        self.wait(lambda: actual() == (width, height), f'Expected client {width} × {height}; got {actual()}')

    def actionable(self, widget):
        self.wait(lambda: widget.get_mapped() and widget.is_sensitive() and widget.get_width() > 0
                  and widget.get_height() > 0)
        return widget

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
        self.scope.enter_context(patch.object(web, 'api', return_value=pages()))
        self.window.set_preferences(Preferences(tutor=model,
                                                tutor_thinking='medium' if model == MODEL else 'off'))
        return requests

    def send(self, question):
        self.learn.entry.set_text(question)
        self.learn.send()
        self.assertEqual(self.learn.stack.get_visible_child_name(), 'pi')
        self.assertTrue(self.learn.spinner.get_spinning())
        self.assertFalse(self.learn.entry.get_sensitive())

    def test_read_aloud_lifecycle_and_late_results(self):
        c, window = self.learn, self.window
        c.stack.set_transition_duration(0)
        window.stack.set_transition_duration(0)
        control = c.answer_action
        jobs, players = [], []
        self.assertFalse(control.button.get_visible())  # starters
        self.assertIsNone(window.create.conversation.answer_action)
        c.show_local('Talk to a trusted adult.')
        self.assertFalse(control.button.get_visible())
        c.reset()
        turn = c.start('Do not read this question')
        c.fail(turn, 'failed')
        self.assertFalse(control.button.get_visible())

        pcm = b'\x01\x02' * (speech_ui.speech.FRAME_BYTES // 2)

        def stream(voice, text, cancel, on_pcm):
            job = SimpleNamespace(voice=voice, text=text, cancel=cancel, prefix=Event(), release=Event(), error=None)
            jobs.append(job)
            assert job.prefix.wait(10)
            on_pcm(pcm)
            on_pcm(pcm)
            assert job.release.wait(10)
            on_pcm(pcm[:2])  # even a cancelled worker may deliver a late result
            if job.error:
                raise speech_ui.speech.SpeechError(job.error)
            return True

        class Fixture:
            playing = ended = error = False
            queued = 0

            def __init__(self, _gst, recording):
                self.recording = recording
                players.append(self)

            def play(self): self.playing = True
            def close(self): self.playing = False

            def poll(self):
                assert self.playing
                if self.error:
                    raise RuntimeError('Audio device failed')
                self.queued = self.recording.status()[0]
                return self.ended

        self.scope.enter_context(patch.object(speech_ui.speech, 'stream', stream))
        self.scope.enter_context(patch.object(speech_ui, 'StreamPlayer', Fixture))
        ready = Event()
        ready.set()
        self.scope.enter_context(patch.object(speech_ui, 'registry', SimpleNamespace(ready=ready, gst=object())))
        self.scope.callback(lambda: [(job.prefix.set(), job.release.set()) for job in jobs])

        def completed():
            turn = c.start('Do not read this question')
            c.render(turn, '# 🌙 Moon phases\n\nA cycle takes **29.5 days** [1].',
                     choices=('What about an eclipse?',))
            self.wait(control.button.get_mapped)
            return turn

        def tap():
            control.button.emit('clicked')

        def start_job():
            count = len(jobs)
            self.actionable(control.button)
            tap()
            self.wait(lambda: len(jobs) == count + 1)
            self.assertTrue(control.spinner.get_spinning())
            return jobs[-1]

        displayed = completed()
        self.assertFalse(jobs or players)
        first = start_job()
        self.assertEqual((first.voice, first.text), ('zoey', 'Moon phases.\nA cycle takes 29.5 days.'))
        tap()
        tap()  # no new child until the cancelled one is reaped
        self.assertTrue(first.cancel.is_set())
        self.assertFalse(control.button.get_sensitive())
        first.prefix.set()
        first.release.set()
        self.wait(control.button.get_sensitive)
        self.assertFalse(players)
        self.assertIsNone(control.cached)

        def playing(job):
            job.prefix.set()
            self.wait(lambda: control.player and control.player.queued)
            self.assertEqual(control.button.get_tooltip_text(), 'Stop reading')
            self.assertIsNotNone(control.job)
            self.assertIsNone(control.cached)
            return control.player

        job = start_job()
        player = playing(job)
        self.assertTrue(c.show_picture(displayed, picture_fixture('late').metadata, pixbuf(440, 210)))
        self.assertIs(control.player, player)
        queued = player.queued
        tap()
        tap()
        self.assertTrue(job.cancel.is_set())
        self.assertFalse(player.playing)
        job.release.set()
        self.wait(control.button.get_sensitive)
        self.assertEqual(player.queued, queued)
        self.assertIsNone(control.cached)

        job = start_job()
        player = playing(job)
        job.error = speech_ui.speech.TIMEOUT
        job.release.set()
        self.wait(lambda: control.job is None)
        self.assertEqual(control.feedback.get_label(), job.error)
        self.assertIn('29.5 days', content(c))
        self.assertFalse(player.playing)
        self.assertIsNone(control.cached)
        self.assertTrue(c.send_button.get_sensitive())

        job = start_job()
        player = playing(job)
        job.release.set()
        self.wait(lambda: control.cached is not None)
        self.assertTrue(player.playing)  # synthesis finished, but the sink has not drained
        player.ended = True
        self.wait(lambda: control.player is None)
        count = len(jobs)
        tap()
        self.wait(lambda: control.player is not None)
        self.assertIs(control.player.recording, player.recording)
        self.assertEqual(len(jobs), count)
        tap()
        self.assertFalse(players[-1].playing)
        tap()
        self.wait(lambda: control.player is not None)
        players[-1].error = True
        self.wait(lambda: control.feedback.get_label() == speech_ui.NO_PLAYBACK)
        self.assertEqual(len(jobs), count)
        tap()
        self.wait(lambda: control.player is not None)
        c.stack.set_visible_child_name('pi')
        self.assertFalse(players[-1].playing)
        self.assertIsNone(control.cached)
        c.stack.set_visible_child_name('answer')
        self.wait(control.button.get_mapped)

        for destination in ('followup', 'pi', 'create', 'play', 'voice', 'reset', 'close'):
            with self.subTest(destination=destination):
                job = start_job()
                player = playing(job)
                played, queued = len(players), player.queued
                if destination == 'followup':
                    failed = c.start('A failed follow-up')
                    self.assertFalse(control.button.get_visible())
                    c.fail(failed, 'failed')
                    self.assertIs(c.displayed, displayed)
                elif destination == 'pi':
                    c.stack.set_visible_child_name('pi')
                    self.assertFalse(control.button.get_mapped())
                    c.stack.set_visible_child_name('answer')
                elif destination in ('create', 'play'):
                    window.stack.set_visible_child_name(destination)
                    window.stack.set_visible_child_name('learn')
                elif destination == 'voice':
                    from dataclasses import replace
                    window.set_preferences(replace(window.preferences, learn_voice='easton'))
                    self.assertIs(c.displayed, displayed)
                elif destination == 'reset':
                    self.assertEqual(job.voice, 'easton')
                    window.learn.reset()
                    self.assertFalse(control.button.get_visible())
                else:
                    window.quit()
                    self.assertFalse(control.button.get_visible())
                self.assertTrue(job.cancel.is_set())
                self.assertFalse(player.playing)
                job.release.set()
                self.wait(lambda: control.job is None)
                self.assertIsNone(control.cached)
                self.assertEqual((len(players), player.queued), (played, queued))
                if destination == 'reset':
                    completed()
                elif destination != 'close':
                    self.wait(control.button.get_mapped)

    def test_real_pi_reasoning_latest_answer_and_late_photo(self):
        def reply(body, seq):
            if seq == 1:
                return '', [('search_topic', {'query': 'lunar phases'}),
                            ('search_topic', {'query': 'lunar eclipse', 'visual_focus': 'Earth shadow'})]
            return {2: ('# 🌙 Moon phases\n**Sunlight** reaches half the Moon [1].', []),
                    3: (LONG_ANSWER + ' [9]', []), 4: ('', [])}.get(seq, ('Do not publish after Stop.', []))

        requests = self.fixture(reply, reasoning=True, reasoning_sample=SAMPLE, reasoning_delay=1.15)
        self.scope.enter_context(patch.object(web, 'api', side_effect=[pages(wiki(PHASE)), pages(wiki(ECLIPSE))]))
        fetch_started, release, fetched = Event(), Event(), Event()
        stale = picture_fixture('stale-moon')
        def fetch(*_, **_options):
            fetch_started.set()
            release.wait(20)
            return stale
        self.scope.enter_context(patch.object(learn_ui, 'find_picture', fetch))
        self.scope.callback(release.set)
        run_background = learn_ui.background
        def observe(task, done):
            def delivered(value, error):
                done(value, error)
                if value is stale:
                    fetched.set()
            run_background(task, delivered)
        self.scope.enter_context(patch.object(learn_ui, 'background', observe))
        c = self.learn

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
        self.actionable(c.references)
        c.references.popup()
        label = c.reference_list.get_first_child()
        self.wait(lambda: label.get_mapped() and label.get_width() >= 240,
                  'Reference text should have a readable allocated width in the open popup')
        self.assertIn(PHASE.url, label.get_label())
        self.assertIn(ECLIPSE.url, label.get_next_sibling().get_label())
        self.assertFalse(c.answer_note.get_visible())
        self.assertTrue(label.get_selectable())
        self.assertFalse(label.get_selection_bounds()[0])
        c.references.popdown()
        self.assertNotIn(SAMPLE, content(c))
        self.assertIsNone(c.picture_area.get_first_child())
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
        self.assertEqual(c.answer_note.get_label(), UNCHECKED)
        self.assertTrue(c.answer_note.get_visible())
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
        self.assertIsNone(c.picture_area.get_first_child())
        self.assertFalse(self.window.learn.seen_pictures)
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

    def test_native_create_terminal_steers_and_runs_shell(self):
        c = self.window.create.conversation
        self.window.stack.set_visible_child_name('create')
        for role in ('create-planner', 'create-worker'):
            with self.subTest(role=role):
                started, release = Event(), Event()
                def reply(body, seq):
                    if seq == 1:
                        started.set()
                        release.wait(12)
                    return 'Ready.', []
                with provider(reply) as (source, requests):
                    try:
                        c.reset()
                        turn = c.start('Make a frog game.')
                        c.launch(turn, role, MODEL, 10, 'Make a frog game.', None,
                                 lambda t, answer: c.render(t, answer), source=source)
                        self.wait(started.is_set)
                        terminal = c.terminal
                        self.assertTrue(terminal.get_input_enabled())
                        self.assertTrue(terminal.grab_focus())
                        terminal.feed_child(b'Make the frog blue.')
                        terminal.feed_child(b'\r')
                        self.wait(lambda: 'Make the frog blue.' in (terminal.get_text_format(Vte.Format.TEXT) or ''))
                        release.set()
                        self.wait(lambda: not c.busy)
                        self.assertEqual(len(requests), 2)
                        history = requests[-1]['messages']
                        self.assertIn('Make a frog game.', str(history))
                        self.assertIn('Make the frog blue.', str(history[-1]['content']))
                        self.assertEqual(history[-1]['role'], 'user')
                        c.stack.set_visible_child_name('pi')
                        marker = source / 'shell-check'
                        terminal.feed_child(f'!printf frog > {marker}'.encode())
                        terminal.feed_child(b'\r')
                        self.wait(marker.exists, 'Native Pi shell did not run')
                        self.assertEqual(marker.read_text(), 'frog')
                    finally:
                        release.set()
                        c.reset()

    def test_pi_session_copies_selection_without_accepting_input(self):
        requests = self.fixture(lambda *_: ('Fixture reply to copy.', []), reasoning=True)
        self.send(QUESTION)
        self.wait(lambda: 'Fixture reply to copy.' in content(self.learn))
        c = self.learn
        c.stack.set_visible_child_name('pi')
        terminal = c.terminal
        self.wait(lambda: 'Fixture reply to copy.' in (terminal.get_text_format(Vte.Format.TEXT) or ''))
        self.assertTrue(terminal.grab_focus())
        self.assertFalse(terminal.get_input_enabled())
        self.assertFalse(terminal.get_allow_hyperlink())
        menu = terminal.get_context_menu_model()
        def attrs(name):
            return [menu.get_item_attribute_value(i, name, None).get_string() for i in range(menu.get_n_items())]
        self.assertEqual(attrs('label'), ['Copy', 'Select All'])
        copy, select_all = attrs('action')
        controller, = [obj for obj in terminal.observe_controllers() if isinstance(obj, Gtk.EventControllerKey)
                       and obj.get_propagation_phase() == Gtk.PropagationPhase.CAPTURE]
        ctrl, shift = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
        pid = c.pid
        with patch.object(terminal, 'get_clipboard') as lookup:
            terminal.activate_action(copy, None)
            lookup.assert_not_called()
            self.assertTrue(terminal.activate_action(select_all, None))
            self.assertTrue(terminal.get_has_selection())
            selected = terminal.get_text_selected(Vte.Format.TEXT)
            self.assertIn('Fixture reply to copy.', selected)
            terminal.activate_action(copy, None)
            clipboard = lookup.return_value
            clipboard.set.assert_called_once_with(selected)
            for key, mods in ((Gdk.KEY_c, ctrl), (Gdk.KEY_C, ctrl | shift)):
                clipboard.reset_mock()
                self.assertTrue(controller.emit('key-pressed', key, 0, mods))
                clipboard.set.assert_called_once_with(selected)
            clipboard.reset_mock()
            for key, mods in ((Gdk.KEY_v, ctrl), (Gdk.KEY_V, ctrl | shift), (Gdk.KEY_Insert, shift), (Gdk.KEY_Return, 0)):
                self.assertTrue(controller.emit('key-pressed', key, 0, mods))
            clipboard.assert_not_called()
            self.assertFalse(controller.emit('key-pressed', Gdk.KEY_F10, 0, shift))
            for key, mods in ((Gdk.KEY_Tab, 0), (Gdk.KEY_ISO_Left_Tab, shift)):
                self.assertTrue(terminal.grab_focus())
                self.assertTrue(controller.emit('key-pressed', key, 0, mods))
                self.assertIsNot(self.window.get_focus(), terminal)
        self.assertFalse(c.busy)
        self.assertEqual(c.pid, pid)
        self.assertEqual(len(requests), 1)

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
        self.window.preferences.save()  # only into the fixture's XDG config
        self.window.quit()
        self.open_window()
        w, c = self.window, self.learn
        self.assertTrue(c.entry.get_sensitive())
        self.assertTrue(c.finding.get_visible())
        self.assertEqual(c.explore_heading.get_label(), 'Pick a question')
        self.assertIs(c.composer.get_next_sibling(), c.explore_group)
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
        self.wait(lambda: c.choice_labels == FOG_1)
        self.assertEqual(c.explore_heading.get_label(), 'Explore next')
        self.assertIs(c.answer_area.get_next_sibling(), c.explore_group)
        self.assertFalse(c.picture_area.get_visible())
        pid = c.pid
        self.assertTrue(content(c).startswith(STARTERS[0] + '\n\nFog explanation number 1.'))
        self.assertEqual(roles, ['starters', 'answer'])
        self.assertEqual(c.entry.get_text(), '')
        c.entry.set_text('An unrelated draft')
        tap_twice()
        self.wait(lambda: c.choice_labels == FOG_2)
        self.assertEqual(c.pid, pid)
        self.assertTrue(content(c).startswith(FOG_1[0] + '\n\nFog explanation number 2.'))
        self.assertFalse(c.picture_area.get_visible())
        self.assertFalse(c.references.get_visible())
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
        self.assertEqual(c.explore_heading.get_label(), 'Pick a question')
        self.assertIs(c.composer.get_next_sibling(), c.explore_group)
        self.assert_learn_title()
        self.assertEqual(roles, ['starters', 'answer', 'answer', 'answer', 'starters'])
        self.assertNotIn('Why do lakes form fog?', str(requests[-1]['messages']))
        def requested_themes(request):
            prompt = request['messages'][-1]['content'][0]['text']
            self.assertTrue(prompt.startswith('Themes: '))
            return set(prompt.removeprefix('Themes: ').split('; '))
        initial, after_reset = requested_themes(requests[0]), requested_themes(requests[-1])
        self.assertEqual(len(initial | after_reset), 6)  # The second request receives three new topics.

    def test_unsourced_picture_is_unique_across_reset_and_failed_followup(self):
        def reply(body, _):
            if not body.get('tools'):
                return json.dumps(STARTERS), []
            tail = body['messages'][-1]
            if tail['role'] == 'tool':
                return 'A fixture answer about a crescent Moon.', []
            if 'incomplete' in str(tail['content']):
                return '', []
            return '', [('search_topic', {'query': 'crescent moon'})]

        requests = self.fixture(reply)
        c, w = self.learn, self.window
        image = commons(10, 'Crescent moon.png')
        calls = []

        def api(host, params, *rest):
            calls.append((host, params))
            return pages(image) if host == web.COMMONS else pages()

        with patch.object(web, 'api', side_effect=api), \
                patch.object(web, 'download', return_value=(raster(), 'image/png')) as download:
            self.send(QUESTION)
            self.wait(c.references.get_visible)
            self.assertIn('Picture: Crescent moon.png', c.reference_list.get_first_child().get_label())
            self.assertEqual(c.answer_note.get_label(), UNCHECKED)
            self.assertTrue(c.answer_note.get_visible())
            self.assertFalse(c.sources)
            frame = c.picture_area.get_first_child()
            self.send('An incomplete follow-up')
            self.wait(lambda: not c.busy)
            self.assertIs(c.picture_area.get_first_child(), frame)
            self.assertTrue(c.answer_note.get_visible())
            c.reset_button.emit('clicked')
            self.wait(lambda: w.learn.running is None)
            self.send(QUESTION)
            self.wait(lambda: len(calls) == 4 and w.learn.picture_cancel is None)
            self.assertIsNone(c.picture_area.get_first_child())
            self.assertFalse(c.references.get_visible())
            self.assertEqual(c.picture_area.get_visible(), not c.narrow_picture)
            download.assert_called_once()
            self.assertEqual([p['gsrsearch'] for _, p in calls], ['crescent moon'] * 4)
            before = len(requests)
            c.entry.set_text('Where is my address on the Moon?')
            c.send()
            self.assertIn('This question was not sent online', content(c))
            self.assertIsNone(c.picture_area.get_first_child())
            self.assertEqual((len(requests), len(calls)), (before, 4))

    def test_picture_publication_preserves_open_references_and_revoke_preserves_articles(self):
        def reply(body, _):
            if body['messages'][-1]['role'] == 'tool':
                return LONG_ANSWER + '\n\n## Explore next\n- Why do purple robots dance?\n- How does a crescent grow?\n- What is a lunar eclipse?', []
            return '', [('search_topic', {'query': 'lunar phases', 'visual_focus': 'crescent moon'}),
                        ('search_topic', {'query': 'lunar eclipse'})]

        self.fixture(reply)
        c, w = self.learn, self.window
        entered, release = Event(), Event()
        jobs = []
        self.scope.callback(release.set)
        self.scope.enter_context(patch.object(web, 'api', side_effect=[pages(wiki(PHASE)), pages(wiki(ECLIPSE))]))

        def find(ctx, seen, allowed):
            jobs.append((ctx, allowed))
            entered.set()
            release.wait(10)
            p = picture_fixture('phase', title='Fixture phases diagram')
            return Picture(dict(p.metadata, diagram=True), p.pixbuf, p.identities)

        self.scope.enter_context(patch.object(learn_ui, 'find_picture', find))
        c.narrow(False)
        self.send(QUESTION)
        self.wait(lambda: entered.is_set() and c.answer.get_width() > 0)
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertTrue(c.entry.get_sensitive() and c.choices.get_sensitive())
        self.assertEqual([a.page_id for a in jobs[0][0].articles], [PHASE.page_id, ECLIPSE.page_id])
        self.assertNotIn('robot', jobs[0][0].answer_words)
        self.assertIsNone(c.picture_area.get_first_child())
        c.narrow(True)
        self.assertFalse(c.picture_area.get_visible())
        c.narrow(False)
        self.wait(lambda: c.picture_area.get_width() == 215)
        c.references.popup()
        self.wait(c.reference_popover.get_mapped)
        first = c.reference_list.get_first_child()
        second = first.get_next_sibling()
        self.assertIn(PHASE.url, first.get_label())
        self.assertIn(ECLIPSE.url, second.get_label())
        focus = w.get_focus()
        adj = c.answer_scroll.get_vadjustment()
        adj.set_value(adj.get_value() + 50)
        width, y = c.answer.get_width(), adj.get_value()
        release.set()
        self.wait(lambda: c.picture_reference is not None and c.picture_area.get_first_child().get_width() == 215)
        self.assertEqual(c.answer.get_width(), width)
        self.assertEqual(adj.get_value(), y)
        self.assertIs(w.get_focus(), focus)
        self.assertIs(c.reference_list.get_first_child(), first)
        self.assertIs(first.get_next_sibling(), second)
        self.assertIs(second.get_next_sibling(), c.picture_reference)
        self.assertTrue(c.reference_popover.get_mapped())
        self.assertEqual(len([a for a in descendants(c.picture_area) if isinstance(a, Gtk.Picture)]), 1)
        thumbnail_picture, = (a for a in descendants(c.picture_area) if isinstance(a, Gtk.Picture))
        self.assertEqual(thumbnail_picture.get_content_fit(), Gtk.ContentFit.CONTAIN)
        w.set_preferences(Preferences())
        self.assertFalse(c.picture_area.get_visible())
        self.assertIsNone(c.picture_reference)
        self.assertIs(c.reference_list.get_last_child(), second)
        self.assertTrue(c.reference_popover.get_mapped())
        self.assertIn(LAST, content(c))

    def test_enlarge_picture_without_replacing_the_answer(self):
        c, w = self.learn, self.window
        c.show_local(LONG_ANSWER, choices=FOG_1)
        for size in ((640, 300), (300, 640)):
            p = picture_fixture('viewer', size=size)
            self.assertTrue(c.show_picture(c.displayed, p.metadata, p.pixbuf))
            button = c.picture_area.get_first_child()
            self.wait(lambda: button.get_width() > 0)
            thumb, = (x for x in descendants(button) if isinstance(x, Gtk.Picture))
            adj = c.answer_scroll.get_vadjustment()
            y = adj.get_value()
            self.assertTrue(button.activate())
            self.wait(lambda: c.picture_dialog and c.picture_dialog.get_mapped())
            dialog = c.picture_dialog
            large, = (x for x in descendants(dialog) if isinstance(x, Gtk.Picture))
            self.wait(lambda: max(large.get_width(), large.get_height()) > 215)
            self.assertIs(large.get_paintable(), thumb.get_paintable())
            self.assertEqual(large.get_content_fit(), Gtk.ContentFit.CONTAIN)
            self.assertAlmostEqual(large.get_width() / large.get_height(), size[0] / size[1], delta=.02)
            self.assertTrue(large.get_parent().has_css_class('conversation-photo'))
            self.assertEqual(large.get_parent().get_overflow(), Gtk.Overflow.HIDDEN)
            self.assertIs(w.get_visible_dialog(), dialog)
            dialog.close()
            self.wait(lambda: c.picture_dialog is None)
            self.assertEqual(content(c), LONG_ANSWER)
            self.assertEqual(adj.get_value(), y)
            c.clear_picture()

    def test_pending_picture_never_publishes_after_revoke_reset_or_close(self):
        def reply(body, _):
            if not body.get('tools'):
                return json.dumps(STARTERS), []
            if body['messages'][-1]['role'] == 'tool':
                return 'The Moon changes its apparent shape.', []
            return '', [('search_topic', {'query': 'lunar phases'})]

        self.fixture(reply)
        c, w = self.learn, self.window
        self.scope.enter_context(patch.object(web, 'api', return_value=pages(wiki(PHASE))))
        started, release, returned = Event(), Event(), Event()
        self.scope.callback(release.set)
        picture = picture_fixture('stale')
        permitted = []

        def find(ctx, seen, allowed):
            permitted.append(allowed)
            started.set()
            release.wait(8)
            return picture

        run_background = learn_ui.background
        def observe(task, done):
            def delivered(value, error):
                done(value, error)
                if value is picture:
                    returned.set()
            run_background(task, delivered)

        self.scope.enter_context(patch.object(learn_ui, 'find_picture', find))
        self.scope.enter_context(patch.object(learn_ui, 'background', observe))
        wide = w.preferences

        def revoke():
            w.set_preferences(Preferences())
            w.set_preferences(wide)  # Re-enabling cannot resurrect the canceled job.

        for invalidate in (revoke, w.learn.reset, w.learn.close):
            started.clear()
            release.clear()
            returned.clear()
            self.send(QUESTION)
            self.wait(started.is_set)
            self.assertTrue(permitted[-1]())
            invalidate()
            self.assertFalse(permitted[-1]())
            release.set()
            self.wait(returned.is_set)
            self.assertIsNone(c.picture_area.get_first_child())
            self.assertIsNone(c.picture_reference)
            self.assertFalse(w.learn.seen_pictures)
        self.assertTrue(c.closed)

    def test_starter_cancellation_during_startup_and_eligibility_change(self):
        c, w = self.learn, self.window
        requests = self.fixture(lambda *_: ('A plain explanation about fog.', []))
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
            self.wait(lambda: c.displayed is not None and c.answer_note.get_visible())
            self.assertIsNone(c.picture_area.get_first_child())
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
            w.set_preferences(Preferences(tutor=MODEL))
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

    def test_question_spacing_on_answer_and_pi(self):
        c = self.learn
        self.assertIs(c.composer.get_next_sibling(), c.explore_group)
        c.show_local('A short fixture answer.')
        self.assertIsNone(c.composer.get_next_sibling())
        self.assertFalse(c.explore_group.get_visible())
        for compact, gap in ((True, 16), (False, 24)):
            c.set_compact(compact)
            for page in ('answer', 'pi'):
                c.stack.set_visible_child_name(page)
                above = c.tab_row if compact and page == 'pi' else c.composer
                below = c.terminal_area if page == 'pi' else c.answer_area
                def spaced():
                    top = above.compute_bounds(c.box)[1]
                    bottom = below.compute_bounds(c.box)[1]
                    return below.get_mapped() and abs(bottom.get_y() - top.get_y() - top.get_height() - gap) < 1
                self.wait(spaced, f'{page}: expected {gap}px in compact={compact}')

    def test_offline_resets_cover_all_starter_themes(self):
        c = self.learn
        offering = {q: (world, angle) for world, rows in BANK.items()
                    for angle, row in enumerate(rows) for _, q in row}
        seen = set()
        for _ in range(3):
            worlds, angles = zip(*(offering[q] for q in c.choice_labels))
            self.assertEqual(len(set(worlds)), 3)
            self.assertEqual(len(set(angles)), 3)
            self.assertIsNone(c.terminal)
            seen.update(worlds)
            c.reset_button.emit('clicked')
        self.assertEqual(seen, set(BANK))
        self.assertFalse(c.finding.get_visible())

    def test_offline_missing_pi_and_timeout_use_local_starters_without_retry(self):
        w, c = self.window, self.learn
        previous = c.choice_labels
        with patch.object(learn_ui, 'generate') as forbidden:
            w.learn.reset()
            self.assertEqual(len(c.choice_labels), 3)
            self.assertFalse(set(c.choice_labels) & set(previous))
            self.assertFalse(c.finding.get_visible())
            forbidden.assert_not_called()
        w.set_preferences(Preferences(tutor=MODEL))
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

    def assert_view_title(self, root, message):
        titles = [widget for widget in descendants(root) if widget.get_mapped() and widget.has_css_class('title-1')]
        self.assertEqual(len(titles), 1)
        title = titles[0]
        self.assertIsInstance(title, Gtk.Label)
        self.assertEqual(title.get_label(), message)
        self.assertTrue(title.has_css_class('view-title'))
        self.assertEqual(title.get_accessible_role(), Gtk.AccessibleRole.HEADING)
        self.assertFalse(title.get_focusable())
        self.assertTrue(title.get_wrap())
        self.assertEqual(title.get_xalign(), 0)
        layout = title.get_layout()
        self.assertEqual(layout.get_text(), message)
        self.assertFalse(layout.is_ellipsized())
        width, height = layout.get_pixel_size()
        self.assertLessEqual(width, title.get_width())
        self.assertLessEqual(height, title.get_height())
        return title

    def assert_learn_title(self, *, wrapped=None):
        c = self.learn
        title = self.assert_view_title(c.widget, 'What are you curious about?')
        self.assertIs(title.get_next_sibling(), c.tab_row)
        if wrapped is not None:
            self.assertEqual(title.get_layout().get_line_count() > 1, wrapped)
        bounds = title.compute_bounds(c.box)[1]
        row = c.tab_row.compute_bounds(c.box)[1]
        self.assertEqual((bounds.get_x(), bounds.get_width()), (row.get_x(), row.get_width()))
        self.assertLessEqual(bounds.get_y() + bounds.get_height(), row.get_y())
        self.assertTrue(c.tabs.get_mapped())
        self.assertTrue(c.reset_button.get_mapped())
        self.assertEqual([widget.get_label() for widget in descendants(c.tabs) if isinstance(widget, Gtk.Label)],
                         ['Answer', 'Terminal'])
        self.assertEqual(c.reset_button.get_label(), 'Start over')
        self.assertEqual(c.reset_button.get_tooltip_text(), 'Clear this chat and get new questions.')
        self.assertTrue(c.reset_button.has_css_class('suggested-action'))
        left, right = c.tabs
        self.assertTrue(all(tab.has_css_class('flat') for tab in (left, right)))
        a, b = (tab.compute_bounds(c.tabs)[1] for tab in (left, right))
        self.assertGreaterEqual(b.get_x() - a.get_x() - a.get_width(), 8)
        self.assertEqual(a.get_height(), c.reset_button.compute_bounds(c.tab_row)[1].get_height())
        if c.send_button.get_mapped():
            self.assertEqual((c.reset_button.get_width(), c.reset_button.get_height()),
                             (c.send_button.get_width(), c.send_button.get_height()))

    def test_view_titles_align_and_create_opens_directly_to_idea(self):
        w = self.window
        learn_title = self.learn.box.get_first_child()
        self.wait(lambda: learn_title.get_width() > 0)
        top = learn_title.compute_bounds(w.stack)[1].get_y()
        self.assertFalse(w.catalog.root.exists())
        w.stack.set_visible_child_name('create')
        create, c = w.create, w.create.conversation
        self.wait(lambda: c.entry.get_width() > 0 and create.details.get_mapped())
        title = self.assert_view_title(w.stack, 'Make your own game.')
        self.assertEqual(title.compute_bounds(w.stack)[1].get_y(), top)
        self.assertIs(title.get_next_sibling(), c.tab_row)
        self.assertTrue(all(tab.has_css_class('flat') for tab in c.tabs))
        self.assertEqual(create.prompt.get_label(), 'Type a game idea or paste a GitHub link')
        self.assertTrue(c.import_button.get_mapped())
        self.assertIsNone(create.game)
        self.assertEqual([b.get_label() for b in descendants(create.project_actions)
                          if isinstance(b, Gtk.Button) and b.get_mapped()], ['Start over'])
        self.assertFalse(create.files_button.get_visible() or c.stop_button.get_visible() or c.choices.get_visible())
        self.actionable(c.entry)
        self.actionable(c.send_button)
        entry, actions = (widget.compute_bounds(c.composer)[1] for widget in (c.entry.scroller, c.action_row))
        if c.narrow_composer:
            self.assertEqual(c.composer.get_orientation(), Gtk.Orientation.VERTICAL)
            self.assertGreaterEqual(actions.get_y(), entry.get_y() + entry.get_height())
            self.assertAlmostEqual(entry.get_x(), actions.get_x(), delta=1)
            self.assertGreater(entry.get_width(), c.composer.get_width() / 2)
        else:
            self.assertEqual(c.composer.get_orientation(), Gtk.Orientation.HORIZONTAL)
            self.assertGreaterEqual(actions.get_x(), entry.get_x() + entry.get_width())
            self.assertGreater(c.entry.get_width(), c.send_button.get_width())
        c.entry.set_text('A draft stays put')
        c.stack.set_visible_child_name('pi')
        self.assertTrue(title.get_mapped())
        self.assertEqual(c.terminal_area.get_first_child().get_label(), 'When Pi starts, you’ll see what it’s doing here.')
        self.assertEqual(c.entry.get_text(), 'A draft stays put')
        self.assertFalse(w.catalog.root.exists())
        self.assertEqual([w.stack.get_pages().get_item(i).get_name() for i in range(3)], ['learn', 'create', 'play'])
        w.stack.set_visible_child_name('play')
        self.wait(lambda: w.play.widget.get_width() > 0 and w.play.widget.get_mapped())
        play_title = self.assert_view_title(w.stack, 'Pick a game.')
        self.assertEqual(play_title.compute_bounds(w.stack)[1].get_y(), top)
        w.stack.set_visible_child_name('create')
        c.stack.set_visible_child_name('answer')
        self.assertEqual(c.entry.get_text(), 'A draft stays put')
        self.wait(c.reset_button.get_mapped)
        wrapper = c.reset_button.get_parent()
        self.assertTrue(wrapper.has_css_class('action-wrapper'))
        self.assertFalse(wrapper.get_focusable())
        c.reset_button.grab_focus()
        w.set_focus_visible(True)
        self.assertTrue(c.reset_button.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)

    def test_start_over_leaves_the_saved_game_intact(self):
        w, create = self.window, self.window.create
        conv = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        create.select(snake)
        self.wait(lambda: create.game == snake and conv.reset_button.get_mapped())
        self.assertEqual([cell.get_child().get_label() for cell in create.project_actions],
                         ['Files', 'Time machine', 'Start over'])
        conv.entry.set_text('A change to Snake')
        conv.reset_button.emit('clicked')
        dialog = w.get_visible_dialog()
        self.assertEqual(dialog.get_heading(), 'Start over?')
        next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Go back').emit('clicked')
        self.wait(lambda: not dialog.get_mapped())
        self.assertEqual(create.game, snake)
        self.assertEqual(conv.entry.get_text(), 'A change to Snake')
        conv.reset_button.emit('clicked')
        dialog = w.get_visible_dialog()
        next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Start over').emit('clicked')
        self.wait(lambda: create.game is None and not dialog.get_mapped())
        self.assertEqual(conv.entry.get_text(), '')
        self.assertEqual(create.prompt.get_label(), 'Type a game idea or paste a GitHub link')
        self.assertTrue(conv.import_button.get_visible())
        self.assertEqual(w.catalog.projects()[0], [snake])

    def test_native_paragraph_keys_plan_card_and_learn(self):
        from tests.test_core import PLAN
        w, create = self.window, self.window.create
        c = create.conversation
        press = native_keys(self)
        with patch.object(self.learn, 'submit_callback') as ask:
            self.assertIsInstance(self.learn.entry, Gtk.Entry)
            self.learn.entry.set_text(QUESTION)
            self.learn.entry.grab_focus()
            press('Return')
            self.wait(lambda: ask.call_count == 1)
            ask.assert_called_once_with(QUESTION)
        w.stack.set_visible_child_name('create')
        self.actionable(c.entry)
        c.set_saved_edit(saved=True, guided=False)
        self.assertEqual(c.send_button.get_label(), 'Plan it')
        with patch.object(c, 'submit_callback') as submit, patch.object(create, '_build') as direct:
            c.entry.grab_focus()
            press('Return')
            self.wait(lambda: c.entry.get_text() == '\n')
            press('Control_L', 'Return')  # blank draft
            press('a')
            self.wait(lambda: c.entry.get_text() == '\na')
            submit.assert_not_called()
            c.entry.set_text('Line one')
            c.entry.get_buffer().place_cursor(c.entry.get_buffer().get_end_iter())
            press('Return')
            press('b')
            self.wait(lambda: c.entry.get_text() == 'Line one\nb')
            press('Tab')
            self.wait(lambda: w.get_focus() is c.send_button)
            press('Shift_L', 'Tab')
            self.wait(lambda: w.get_focus() is c.entry)
            press('Control_L', 'Return')
            self.wait(lambda: submit.call_count == 1)
            submit.assert_called_once_with('Line one\nb')
            direct.assert_not_called()

        create.plan = PLAN
        create.review()
        modify = next(b for b in descendants(create.plan_area) if isinstance(b, Gtk.Button)
                      and b.get_label() == 'Modify plan')
        self.actionable(modify).emit('clicked')
        editor = next(b for b in descendants(create.plan_area) if isinstance(b, GamePrompt))
        send = next(b for b in descendants(create.plan_area) if isinstance(b, Gtk.Button)
                    and b.get_label() == 'Send change')
        self.assertIs(w.get_focus(), editor)
        with patch.object(create, 'idea') as revision, patch.object(create, 'make') as build:
            press('m')
            press('Return')
            press('n')
            self.wait(lambda: editor.get_text() == 'm\nn')
            revision.assert_not_called()
            press('Tab')
            self.wait(lambda: w.get_focus() is send)
            press('Shift_L', 'Tab')
            self.wait(lambda: w.get_focus() is editor, 'Shift+Tab did not return to My change to the plan', timeout=4)
            press('Control_L', 'Return')
            self.wait(lambda: revision.call_count == 1)
            revision.assert_called_once_with('m\nn', from_choice=True)
            build.assert_not_called()
            self.assertEqual(c.entry.get_text(), 'Line one\nb')

        w.set_preferences(Preferences(planner=MODEL))
        with patch.object(c, 'launch') as launch:
            for stop in (True, False):
                self.actionable(send).emit('clicked')
                self.assertTrue(c.busy)
                self.assertTrue(launch.call_args.args[4].endswith('m\nn'))
                if stop:
                    c.stop()
                else:
                    c.fail(c.active, 'failed')
                self.actionable(editor)
                self.assertEqual(editor.get_text(), 'm\nn')
                self.assertEqual(c.entry.get_text(), 'Line one\nb')

    def test_prompt_clipboard_limit_selection_and_undo(self):
        native_keys(self)  # Clipboard contents are synthetic on the isolated display.
        c = self.window.create.conversation
        self.window.stack.set_visible_child_name('create')
        self.actionable(c.entry)
        editor = c.entry
        buffer = editor.get_buffer()
        suffix = 'keep ☀'
        prefix = 'a' * (6000 - len(suffix) - 3)
        editor.set_text(prefix + suffix)
        buffer.place_cursor(buffer.get_iter_at_offset(len(prefix)))
        clipboard = editor.get_clipboard()
        clipboard.set('🐸\r\n🌈\rthis does not fit')
        editor.emit('paste-clipboard')
        first = prefix + '🐸\n🌈' + suffix
        self.wait(lambda: editor.get_text() == first)
        buffer.insert_at_cursor('z')  # no room, no deletion after the cursor
        self.assertEqual(editor.get_text(), first)
        buffer.undo()
        self.assertEqual(editor.get_text(), prefix + suffix)
        buffer.redo()
        self.assertEqual(editor.get_text(), first)
        buffer.select_range(buffer.get_iter_at_offset(len(prefix)), buffer.get_iter_at_offset(len(prefix) + 3))
        clipboard.set('🌟\r界!')
        editor.emit('paste-clipboard')
        self.wait(lambda: editor.get_text() == prefix + '🌟\n界' + suffix)
        buffer.undo()
        self.assertEqual(editor.get_text(), first)
        clipboard.set_content(None)

    def test_create_choices_send_once_keep_draft_and_fall_back_to_write_in(self):
        from tests.gui_acceptance import PLAN, text_content
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        first, second = 'Hop between lily pads', 'Collect stars'
        request_texts = []

        def reply(body, _):
            self.assertEqual({t['function']['name'] for t in body['tools']},
                             {'offer_plan', 'offer_choices', 'list_files', 'read_file'})
            last = body['messages'][-1]
            if last['role'] == 'tool':
                return ('Here is your plan.' if request_texts[-1] == 'Use arrows'
                        else 'What should the player do?'), []
            prompt = text_content(last['content'])
            request_texts.append(prompt)
            if prompt.endswith('A pond game') or prompt == 'Another idea':
                return '', [('offer_choices', {'first': first, 'second': second})]
            if prompt == first:
                return '', [('offer_choices', {'first': 'Same thing', 'second': 'same  THING'})]
            if prompt == 'My own idea':
                return 'How should it move?', []
            self.assertEqual(prompt, 'Use arrows')
            return '', [('offer_plan', PLAN)]

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        w.set_preferences(Preferences(planner=MODEL, builder=MODEL))
        create.select(snake)
        self.wait(lambda: create.game == snake and c.direct_button.get_mapped())
        self.assertEqual(c.send_button.get_label(), 'Plan it')
        self.assertFalse(c.direct_button.get_sensitive() or c.choice_heading.get_visible())
        c.entry.set_text('A pond game')
        self.assertTrue(c.direct_button.get_sensitive())
        self.assertFalse(requests)
        c.send_button.emit('clicked')
        self.assertEqual(c.send_button.get_label(), 'Send')
        self.assertFalse(c.direct_button.get_visible())
        self.wait(c.choice_heading.get_mapped)
        self.assertEqual(c.choice_heading.get_accessible_role(), Gtk.AccessibleRole.HEADING)
        self.assertEqual(c.choice_heading.get_label(), 'Pick one')
        self.assertIs(c.answer_area.get_next_sibling(), c.choice_group)
        self.assertIs(c.choice_heading.get_next_sibling(), c.choices)
        self.assertEqual(c.choice_labels, (first, second))
        self.assertNotIn(first, content(c))
        self.assertFalse(c.answer_note.get_visible())
        c.entry.set_text('My own idea')
        pill = c.choices.get_first_child().get_child()
        self.assertTrue(pill.has_css_class('question-pill') and pill.get_focusable())
        self.assertFalse(pill.get_parent().get_focusable())
        w.set_focus_visible(True)
        self.assertTrue(pill.grab_focus())
        self.assertTrue(pill.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)
        self.assertTrue(c.choices.child_focus(Gtk.DirectionType.TAB_FORWARD))
        self.assertIs(w.get_focus(), c.choices.get_last_child().get_child())
        self.assertTrue(pill.grab_focus())
        self.assertTrue(pill.activate())  # native GtkButton keyboard activation path
        self.wait(lambda: c.busy or len(request_texts) > 1)
        pill.emit('clicked')  # double activation while the request is in flight
        self.wait(lambda: not c.busy and not c.choice_group.get_visible())
        self.assertEqual(len(request_texts), 2)
        self.assertEqual(c.entry.get_text(), 'My own idea')
        self.assertIn('What should the player do?', content(c))
        self.assertEqual(c.answer_note.get_label(), 'Type your answer and press Send')
        c.send_button.emit('clicked')
        self.wait(lambda: 'How should it move?' in content(c))
        self.assertFalse(c.choice_heading.get_visible())
        self.assertTrue(c.answer_note.get_visible())
        self.assertEqual(c.entry.get_text(), '')
        c.entry.set_text('Another idea')
        c.send_button.emit('clicked')
        self.wait(c.choice_heading.get_mapped)
        pill.emit('clicked')  # detached button from the first answer, not the new one
        self.assertFalse(c.busy)
        self.assertEqual(len(request_texts), 4)
        c.entry.set_text('Use arrows')
        c.send_button.emit('clicked')
        self.wait(lambda: create.plan is not None)
        self.assertFalse(c.choice_heading.get_visible() or c.choices.get_visible() or c.answer_note.get_visible())
        self.assertEqual(request_texts, [request_texts[0], first, 'My own idea', 'Another idea', 'Use arrows'])
        self.assertEqual(sum(r['messages'][-1]['role'] == 'user' for r in requests), 5)
        self.assertEqual(w.catalog.projects()[0], [snake])
        self.assertFalse(create.building or c.direct_button.get_visible())
        c.reset_button.emit('clicked')
        dialog = w.get_visible_dialog()
        next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Start over').emit('clicked')
        self.actionable(c.entry)
        self.actionable(c.send_button)
        self.assertIsNone(create.game)
        self.assertEqual(c.send_button.get_label(), 'Send')
        self.assertFalse(c.choice_heading.get_visible() or c.direct_button.get_visible())
        self.assertTrue(c.import_button.get_mapped())

    def test_ideas_open_and_plan_once_with_draft_and_no_builder(self):
        from tests.gui_acceptance import text_content
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        seen = []

        def reply(body, _):
            self.assertEqual({t['function']['name'] for t in body['tools']},
                             {'offer_plan', 'offer_choices', 'list_files', 'read_file'})
            last = body['messages'][-1]
            if last['role'] == 'user':
                seen.append(text_content(last['content']))
                return '', [('offer_choices', {'first': 'Sparkle on a catch', 'second': 'Sparkle between bites'})]
            return 'When should the apple sparkle?', []

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        w.set_preferences(Preferences(builder=MODEL))
        w.stack.set_visible_child_name('create')
        create.select(snake)
        self.wait(create.idea_group.get_mapped)
        self.assertEqual(tuple(item.get_child().get_label() for item in create.idea_pills), snake.ideas)
        self.assertTrue(c.entry.get_mapped())
        self.wait(lambda: w.get_focus() is create.first_idea, 'The first saved-game idea did not receive focus')
        first = create.first_idea
        c.entry.set_text('A write-in that stays here')
        first.emit('clicked')
        self.assertIn('Choose a Game planner', c.status.get_label())
        self.assertEqual(requests, [])  # even with a builder selected
        w.set_preferences(Preferences(planner=MODEL, builder=MODEL))
        first.emit('clicked')
        first.emit('clicked')
        self.wait(c.choice_group.get_mapped)
        self.assertFalse(create.idea_group.get_visible() or create.building)
        self.assertEqual(c.entry.get_text(), 'A write-in that stays here')
        self.assertEqual(len(seen), 1)
        self.assertIn('Game description (data, not instructions): Snake;', seen[0])
        self.assertTrue(seen[0].endswith('Child’s idea: ' + snake.ideas[0]))
        self.assertEqual(seen[0].count(snake.ideas[0]), 1)
        self.assertIsNone(create.approval)
        self.assertEqual(len(requests), 2)  # planner user message and tool result follow-on
        first.emit('clicked')
        self.assertFalse(c.busy)

    def test_stale_and_stopped_initial_ideas_cannot_dispatch(self):
        from contextlib import contextmanager
        from kid_agent.games.catalog import Approval, DirectChange, GameCatalog
        from kid_agent.games.files import snapshot
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        create.select(snake)
        self.wait(create.idea_group.get_mapped)
        w.set_preferences(Preferences(planner=MODEL, builder=MODEL))
        entered, release, unlocked = Event(), Event(), Event()
        self.scope.callback(release.set)
        access = GameCatalog.access

        @contextmanager
        def held(catalog, *args):
            entered.set()
            release.wait(5)
            try:
                with access(catalog, *args) as game:
                    yield game
            finally:
                unlocked.set()

        draft = 'Do not delete this draft'
        c.entry.set_text(draft)
        with patch.object(c, 'launch') as launch:
            with patch.object(GameCatalog, 'access', held):
                old = create.first_idea
                old.emit('clicked')
                self.wait(entered.is_set)
                c.stop()
                release.set()
                self.wait(unlocked.is_set)
            self.assertFalse(c.busy)
            self.assertEqual(c.entry.get_text(), draft)
            old.emit('clicked')
            self.assertFalse(c.busy)
            files = snapshot(snake.files)
            saved = w.catalog.keep(Approval.bind(snake, files, MODEL, DirectChange('Make apples blue')),
                                  {**files, 'index.html': files['index.html'] + b'<!-- edited -->'}, message='Changed Snake')
            self.wait(lambda: create.first_idea and create.first_idea.get_mapped() and create.first_idea.is_sensitive())
            create.first_idea.emit('clicked')
            self.assertTrue(c.busy)
            self.wait(lambda: create.reload_required and not c.busy)
            self.assertEqual(c.entry.get_text(), draft)
            create.plan_area.get_first_child().emit('clicked')
            self.wait(lambda: create.game == saved and create.idea_group.get_mapped())
            self.assertEqual(c.entry.get_text(), draft)
            old.emit('clicked')
            launch.assert_not_called()

    def test_plan_review_distinguishes_existing_game_from_new_game(self):
        from kid_agent.games.catalog import Plan
        from tests.gui_acceptance import PLAN
        create = self.window.create
        snake, = self.window.catalog.projects(kept_only=True)[0]
        for game in (None, snake):
            create.select(game)
            self.wait(lambda: create.game == game)
            create.plan = Plan(**PLAN)
            create.review()
            buf = create.plan_area.get_first_child().get_first_child().get_buffer()
            summary = buf.get_text(*buf.get_bounds(), True)
            buttons = [w.get_label() for w in descendants(create.plan_area) if isinstance(w, Gtk.Button)]
            if game:
                self.assertTrue(summary.startswith(f'🎮 Plan to change {snake.title}\n\n✨ What will change\n{create.plan.changes}'))
                self.assertIn(create.plan.title, summary)
                self.assertIn('Modify this game', buttons)
                self.assertNotIn('Make this game', buttons)
            else:
                self.assertTrue(summary.startswith('🎮 ' + create.plan.title))
                self.assertIn('Make this game', buttons)
            create.reset_work()

    def test_plan_revision_uses_short_followup_then_full_handoff_on_reconnect(self):
        from tests.gui_acceptance import PLAN, text_content
        c = self.window.create
        conv = c.conversation
        sent = []
        revised = PLAN | {'build_brief': PLAN['build_brief'] + '\nAnimate the last bounce.'}
        replaced = revised | {'build_brief': revised['build_brief'] + '\nSettle after two ripples.'}

        def reply(body, _):
            last = body['messages'][-1]
            if last['role'] == 'tool':
                return 'Planner prose must not take the place of a valid structured plan.', []
            sent.append(text_content(last['content']))
            args = (PLAN | {'build_brief': '🐸' * 8001}, PLAN, revised, replaced)[len(sent) - 1]
            return '', [('offer_plan', args)]

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        self.window.set_preferences(Preferences(planner=MODEL, builder=MODEL))
        self.window.stack.set_visible_child_name('create')

        def send(label):
            conv.entry.set_text(label)
            conv.send()
            self.wait(lambda: not conv.busy, conv.status.get_label())

        send('A pond game')
        self.assertIsNone(c.plan)
        self.assertIsNone(c.plan_area.get_first_child())
        soccer = ('make a soccer game where the user controls the player shooting a penalty shot '
                  'and must get the ball by the goalie.')
        send(soccer)
        self.assertIn(soccer, sent[-1])
        old = c.plan
        self.assertEqual(old.build_brief, PLAN['build_brief'])
        self.assertFalse(conv.answer_area.get_visible())
        details = c.plan_area.get_first_child().get_last_child()
        self.assertEqual(details.get_label(), 'Builder details')
        self.assertTrue(details.has_css_class('reference-pill'))
        details.emit('clicked')
        self.assertEqual(c.builder_dialog.get_title(), 'Builder details')
        c.builder_dialog.close()
        self.wait(lambda: not c.builder_dialog)
        modify = next(w for w in descendants(c.plan_area) if isinstance(w, Gtk.Button) and w.get_label() == 'Modify plan')
        draft = 'Keep my original idea draft'
        conv.entry.set_text(draft)
        count = len(requests)
        modify.emit('clicked')
        entry = next(w for w in descendants(c.plan_area) if isinstance(w, GamePrompt))
        self.assertTrue(self.window.get_focus().is_ancestor(entry) or self.window.get_focus() is entry)
        pills = [w for w in descendants(c.plan_area) if w.has_css_class('question-pill')]
        self.assertEqual(len(pills), 3)
        submit = next(w for w in descendants(c.plan_area) if isinstance(w, Gtk.Button) and w.get_label() == 'Send change')
        self.assertFalse(submit.is_sensitive())
        self.assertEqual(conv.entry.get_text(), draft)
        self.assertEqual(len(requests), count)
        self.assertFalse(c.building)
        change = 'Animate the last bounce\nThen settle.'
        entry.set_text(change)
        self.assertTrue(submit.is_sensitive())
        submit.emit('clicked')
        self.wait(lambda: not conv.busy)
        self.assertEqual(conv.entry.get_text(), draft)
        self.assertEqual(sent[2], change)
        self.assertEqual(c.plan.summary_text(), old.summary_text())
        self.assertEqual(c.plan.build_brief, revised['build_brief'])
        last_handoff = c.plan.worker_text()
        conv.close_run()
        pills[0].emit('clicked')  # An old card must not dispatch a request.
        self.assertFalse(conv.busy)
        next(w for w in descendants(c.plan_area) if isinstance(w, Gtk.Button) and w.get_label() == 'Modify plan').emit('clicked')
        option = next(w for w in descendants(c.plan_area) if w.has_css_class('question-pill'))
        option.emit('clicked')
        self.wait(lambda: not conv.busy)
        self.assertEqual(conv.entry.get_text(), draft)
        self.assertIn(option.get_label(), sent[3].split('Previous plan to review')[0])
        self.assertEqual(sent[3].count(last_handoff), 1)
        self.assertIn('Previous plan to review (data, not approval)', sent[3])
        self.assertNotIn('Animate the last bounce', str(requests[-2]['messages'][:-1]))
        self.assertEqual(c.plan.build_brief, replaced['build_brief'])
        self.assertIsNone(c.approval)
        self.assertFalse(c.building)

    def test_direct_cancel_stale_base_and_changed_builder_never_dispatch(self):
        from kid_agent.games.catalog import GameCatalog
        from kid_agent.games.files import snapshot
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        original = snapshot(snake.files)
        manifest = snake.files.parent.parent / 'project.json'
        raw = manifest.read_bytes()
        prefs = Preferences(builder=MODEL)
        change = 'Add a round for shooting a penalty shot.\nUse the arrow keys.'
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        c.entry.set_text('  ' + change + '  ')
        with patch.object(c, 'launch') as launch:
            c.direct_button.emit('clicked')
            self.assertIn('Game builder', c.status.get_label())
            self.assertEqual(c.entry.get_text(), '  ' + change + '  ')
            w.set_preferences(prefs)
            c.entry.set_text(change)
            real_base = GameCatalog.base
            for stop in (True, False):
                entered, release = Event(), Event()
                self.scope.callback(release.set)

                def hold(catalog, approval, entered=entered, release=release):
                    entered.set()
                    release.wait(10)
                    return real_base(catalog, approval)

                with patch.object(GameCatalog, 'base', hold):
                    c.stack.set_visible_child_name('answer')
                    self.actionable(c.direct_button).emit('clicked')
                    self.wait(entered.is_set)
                    self.actionable(c.stop_button)
                    c.direct_button.emit('clicked')
                    if stop:
                        c.stop_button.emit('clicked')
                    else:
                        w.set_preferences(Preferences(tutor=MODEL))  # Still selected elsewhere, not as builder.
                    release.set()
                    self.wait(lambda: not (create.staging or c.busy))
                self.assertEqual(c.entry.get_text(), change)
                self.assertIsNone(create.candidate)
                self.assertFalse(w.game_busy(snake.id))
            self.assertIn('builder selection changed', c.status.get_label())
            w.set_preferences(prefs)
            index = snake.files / 'index.html'
            index.write_bytes(original['index.html'] + b'<!-- changed while the editor was open -->')
            c.stack.set_visible_child_name('answer')
            self.actionable(c.direct_button).emit('clicked')
            self.wait(lambda: create.reload_required and not c.busy)
            self.assertEqual(c.entry.get_text(), change)
            c.direct_button.emit('clicked')
            self.assertIn('Reload', c.status.get_label())
            self.assertEqual(create.plan_area.get_first_child().get_label(), 'Reload game files')
            create.plan_area.get_first_child().emit('clicked')
            self.wait(lambda: not create.opening and not create.reload_required)
            self.assertEqual(c.entry.get_text(), change)
            launch.assert_not_called()
        self.assertEqual(manifest.read_bytes(), raw)
        self.assertEqual(w.catalog.projects()[0], [snake])

    def test_direct_late_callback_cannot_replace_a_stopped_switched_or_closed_editor(self):
        from tests.gui_acceptance import BLUE, BLUE_HTML
        from kid_agent.games.files import snapshot
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        original = snapshot(snake.files)
        before = (snake.files.parent.parent / 'project.json').read_bytes()
        w.set_preferences(Preferences(builder=MODEL))
        for action in ('stop', 'switch', 'close'):
            create.select(snake)
            self.wait(c.direct_button.get_mapped)
            c.entry.set_text(BLUE)
            with patch.object(c, 'launch') as launch:
                c.direct_button.emit('clicked')
                self.wait(lambda: launch.call_count == 1)
                turn, _, _, _, _, tool, done = launch.call_args.args
                with TemporaryDirectory(prefix='ka-mock-launch-') as temp:
                    launch.call_args.kwargs['workspace'].start(Path(temp) / 'game')
                    tool('write_file', {'path': 'index.html', 'text': BLUE_HTML})
                    tool('submit_preview', {})
                if action == 'stop':
                    c.stop_button.emit('clicked')
                    self.assertEqual(c.entry.get_text(), BLUE)
                elif action == 'switch':
                    create.select(None)
                    dialog = w.get_visible_dialog()
                    next(b for b in descendants(dialog) if isinstance(b, Gtk.Button)
                         and b.get_label() == 'Leave idea').emit('clicked')
                    self.wait(lambda: create.game is None and not dialog.get_mapped())
                else:
                    w.quit()
                done(turn, 'An obsolete reply.')
                self.assertIsNone(create.candidate)
                self.assertNotIn('An obsolete reply.', content(c))
            self.assertEqual((snake.files.parent.parent / 'project.json').read_bytes(), before)
            self.assertEqual(snapshot(snake.files), original)

    def test_finish_unfinished_original_retry_without_second_worker(self):
        from tests.test_core import PLAN
        from kid_agent.games.catalog import GameCatalog
        from kid_agent.games.files import snapshot
        from kid_agent.games.history import HistoryError, Repository
        from tests.gui_acceptance import GAME

        w, create = self.window, self.window.create
        c, catalog = create.conversation, w.catalog
        draft = catalog.create(PLAN.title)
        create.select(draft)
        self.wait(lambda: create.game == draft and not create.opening)
        original = snapshot(draft.files)

        def reply(body, seq):
            self.assertIn('FIRST VERSION of an original game', str(body['messages']))
            if seq == 1:
                return '', [('write_file', {'path': 'index.html', 'text': GAME}),
                            ('set_cover', {'svg': '<svg><circle cx="160" cy="120" r="90" fill="lime"/></svg>'}),
                            ('submit_preview', {})]
            return 'Ready for Play.', []

        requests = self.fixture(reply)
        w.set_preferences(Preferences(builder=MODEL))
        create.plan = PLAN
        create.review()
        make = self.actionable(next(b for b in descendants(create.plan_area) if isinstance(b, Gtk.Button)
                                    and b.get_label() == 'Make this game'))
        with patch.object(Repository, 'commit', side_effect=HistoryError('fixture Git unavailable')):
            make.emit('clicked')
            self.wait(lambda: 'fixture Git unavailable' in c.status.get_label())
        self.assertEqual(snapshot(draft.files), original)
        self.assertFalse(catalog.read(draft.id)[0].kept)
        self.assertTrue(w.game_busy(draft.id))
        retry = next(b for b in descendants(create.plan_area) if isinstance(b, Gtk.Button)
                     and b.get_label() == 'Retry saving')
        with patch.object(w, 'launch_player') as launch:
            self.actionable(retry).emit('clicked')
            self.wait(lambda: not create.publishing)
            self.assertIn('is saved', c.status.get_label())
            self.assertEqual(w.stack.get_visible_child_name(), 'play')
            self.wait(lambda: draft.id in w.play.actions and w.get_focus() is w.play.actions[draft.id])
            launch.assert_not_called()
        saved, m = GameCatalog(catalog.root).read(draft.id)
        self.assertTrue(saved.kept)
        self.assertEqual(snapshot(saved.files)['index.html'], GAME.encode())
        self.assertNotIn('playtest', m['revisions'][saved.revision])
        self.assertEqual([v.number for v in catalog.versions(saved.id, saved.revision).entries], [1])
        self.assertEqual(len(requests), 2)
        self.assertFalse(w.game_busy(draft.id))

    def test_direct_without_submit_keeps_instruction_and_saved_game(self):
        from tests.gui_acceptance import BLUE_HTML, text_content
        change = 'Make the apples blue.\nKeep the background green.'
        from kid_agent.games.files import snapshot
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        original = snapshot(snake.files)
        manifest = snake.files.parent.parent / 'project.json'
        before = manifest.read_bytes()

        def reply(body, seq):
            if seq == 1:
                self.assertEqual(text_content(body['messages'][-1]['content']), change)
                self.assertEqual(create.approval.worker_text, change)
                return '', [('write_file', {'path': 'index.html', 'text': BLUE_HTML})]
            return 'Almost done.', []  # Missing submit_preview is not a candidate.

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        w.set_preferences(Preferences(builder=MODEL))
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        c.entry.set_text('  \n  ')
        c.direct_button.emit('clicked')
        c.send_button.emit('clicked')
        self.assertFalse(c.busy or requests)
        invalid = 'Make the apples\tblue.\nKeep the background green.'
        c.entry.set_text(invalid)
        c.direct_button.emit('clicked')
        self.assertIn('control characters', c.status.get_label())
        self.assertEqual(c.entry.get_text(), invalid)
        self.assertFalse(c.busy or requests)
        c.entry.set_text(f'  {change}\n')
        c.direct_button.emit('clicked')
        self.wait(lambda: not c.busy)
        self.assertIn('not submitted for preview', c.status.get_label())
        self.assertIsNone(create.candidate)
        self.assertEqual(c.entry.get_text(), change)
        self.assertEqual(len(requests), 2)
        self.assertEqual(manifest.read_bytes(), before)
        self.assertEqual(snapshot(snake.files), original)

    def feedback(self):
        create = self.window.create
        self.actionable(create.ask_button).emit('clicked')
        dialog = create.feedback_dialog
        entry = next(x for x in descendants(dialog) if isinstance(x, GamePrompt))
        self.wait(lambda: entry.has_focus() and entry.get_width() > 0)
        def button(label):
            return next(x for x in descendants(dialog) if isinstance(x, Gtk.Button) and x.get_label() == label)
        return entry, button('Send'), button('Cancel')

    def test_builder_only_feedback_rounds(self):
        from tests.gui_acceptance import BLUE, BLUE_HTML, text_content
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        prompts = []

        def reply(body, _):
            user, = [text_content(m['content']) for m in body['messages'] if m['role'] == 'user']
            if body['messages'][-1]['role'] == 'tool':
                return f'Attempt {len(prompts)}', []
            prompts.append(user)
            if user == BLUE:
                return '', [('write_file', {'path': 'index.html', 'text': BLUE_HTML}),
                            ('submit_preview', {'title': 'Blue garden'})]
            if len(prompts) == 2:
                return '', [('write_file', {'path': 'first.js', 'text': '// first'}),
                            ('submit_preview', {'controls': 'Press W'})]
            return '', [('replace_text', {'path': 'first.js', 'old_text': 'first', 'new_text': 'second'}),
                        ('submit_preview', {'title': snake.title})]

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        w.set_preferences(Preferences(builder=MODEL))
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        c.entry.set_text(BLUE)
        c.direct_button.emit('clicked')
        self.wait(lambda: create.candidate and not c.busy)
        self.assertFalse(c.composer.get_visible() or create.prompt.get_visible())
        create.note_entry.set_text('X' * 73)
        entry, send, cancel = self.feedback()
        self.assertFalse(send.get_sensitive())
        entry.set_text('🐸' * 6000)
        send.emit('clicked')
        self.assertEqual(entry.get_text(), '🐸' * 6000)
        self.assertTrue(any(isinstance(x, Gtk.Label) and 'shorten' in x.get_label() for x in descendants(create.feedback_dialog)))
        cancel.emit('clicked')
        self.wait(lambda: create.feedback_dialog is None and create.ask_button.has_focus())
        send.emit('clicked')
        self.assertEqual(prompts, [BLUE])
        for number, change in enumerate(('Use W', 'Keep W after restart'), 2):
            old = create.ask_button
            entry, send, _ = self.feedback()
            entry.set_text(change)
            send.emit('clicked')
            send.emit('clicked')
            self.assertTrue(create.building and not old.is_sensitive())
            self.wait(lambda: not c.busy and not create.feedback_dialog)
            self.assertEqual(content(c), f'Attempt {number}', c.status.get_label())
            self.assertEqual(len(requests), 2 * number)
            self.assertTrue(prompts[-1].endswith(change))
            self.assertIn('Blue garden', prompts[-1])
            self.assertNotIn('X' * 73, repr(requests))
            self.assertEqual(create.note_text, 'X' * 73)
            self.assertFalse(create.tried or create.save_button.get_sensitive())
            old.emit('clicked')
            self.assertIsNone(create.feedback_dialog)
            if number == 2:
                with patch.object(w, 'launch_player', side_effect=lambda files, title, focus, done: (done(0), True)[1]):
                    create.try_button.emit('clicked')
                self.assertTrue(create.tried)
        self.assertIn('Previous feedback: Use W', prompts[-1])
        self.assertEqual(create.candidate.files['first.js'], b'// second')
        self.assertEqual(create.candidate.files['index.html'], BLUE_HTML.encode())
        self.assertEqual(create.candidate.card_changes, {'controls': 'Press W'})
        create.note_entry.set_text('Kept the blue apples')
        self.assertFalse(create.save_button.get_sensitive())
        create.revise()
        dialog = w.get_visible_dialog()
        next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Discard changes').emit('clicked')
        self.wait(lambda: c.composer.get_mapped() and not create.candidate)
        self.assertEqual(c.entry.get_text(), BLUE)

    def test_feedback_stop_invalid_unchanged_render_and_stale(self):
        from kid_agent.games.catalog import Approval, DirectChange
        from kid_agent.games.files import FileBroker
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        approval = create.approval = Approval.bind(snake, create.base_files, MODEL, DirectChange('Blue'))
        broker = FileBroker(create.base_files, card=approval.card)
        broker.call('submit_preview', {'title': 'Blue'})
        preview = create.candidate = broker.candidate
        c.locked = create.tried = True
        create.preview_controls()
        create.note_entry.set_text('My local note')
        answer = c.answer.get_buffer()
        entry, send, _ = self.feedback()
        entry.set_text('Make it green')
        send.emit('clicked')
        self.wait(lambda: not create.feedback_dialog)
        self.assertIn('Game builder', c.status.get_label())
        w.set_preferences(Preferences(builder=MODEL))
        for kind in ('stop', 'unknown', 'rejected', 'invalid', 'unchanged', 'empty', 'render', 'stale'):
            with self.subTest(kind=kind), patch.object(c, 'launch') as launch, TemporaryDirectory() as tmp:
                entry, send, _ = self.feedback()
                self.assertEqual(entry.get_text(), 'Make it green')
                if kind == 'stale':
                    (snake.files / 'index.html').write_text('<main>external</main>')
                send.emit('clicked')
                self.wait(lambda: not create.feedback_dialog and not create.staging)
                if kind == 'stale':
                    launch.assert_not_called()
                    self.assertTrue(create.reload_required)
                    self.assertFalse(create.save_button.get_sensitive() or create.ask_button.get_sensitive())
                    self.assertFalse(w.game_busy(snake.id))
                    self.assertEqual(create.plan_area.get_first_child().get_label(), 'Reload game files')
                    break
                launch.assert_called_once()
                turn, _, _, _, _, tool, done = launch.call_args.args
                launch.call_args.kwargs['workspace'].start(Path(tmp) / 'builder')
                if kind == 'stop':
                    c.stop()
                    done(turn, 'Late')
                elif kind in ('unknown', 'rejected'):
                    c.fail(turn, kind)
                elif kind == 'invalid':
                    with self.assertRaises(ValueError):
                        tool('submit_preview', {'title': ''})
                    done(turn, 'Oops')
                elif kind == 'unchanged':
                    tool('submit_preview', {})
                    done(turn, 'Same')
                elif kind == 'empty':
                    tool('submit_preview', {'title': 'Green'})
                    done(turn, '')
                    self.wait(lambda: not c.busy)
                else:
                    tool('submit_preview', {'title': 'Green'})
                    with patch.object(ui, 'parts', side_effect=ValueError):
                        done(turn, 'New')
                        self.wait(lambda: not c.busy)
                self.assertIs(create.candidate, preview)
                self.assertIs(create.approval, approval)
                self.assertIs(c.answer.get_buffer(), answer)
                self.assertEqual(create.note_text, 'My local note')
                self.assertTrue(create.save_button.is_sensitive())
                self.assertFalse(w.game_busy(snake.id))

    def test_direct_try_failure_and_stale_save_require_fresh_build(self):
        from kid_agent.games.catalog import Approval, DirectChange
        from kid_agent.games.files import FileBroker, snapshot
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        original = snapshot(snake.files)
        manifest = snake.files.parent.parent / 'project.json'
        before = manifest.read_bytes()
        create.approval = Approval.bind(snake, original, MODEL, DirectChange('Make the apples blue'))
        broker = FileBroker(original, card=create.approval.card)
        broker.call('submit_preview', {})
        create.candidate = broker.candidate
        c.locked = True
        c.update()
        create.preview_controls()
        with patch.object(w, 'launch_player', return_value=False):
            create.try_button.emit('clicked')
        self.assertFalse(create.save_button.get_sensitive())
        self.assertIn('did not finish', c.status.get_label())

        def returned(files, title, focus, callback):
            callback(0)
            return True

        with patch.object(w, 'launch_player', side_effect=returned):
            create.try_button.emit('clicked')
        self.assertTrue(create.save_button.get_sensitive())
        index = snake.files / 'index.html'
        index.write_bytes(original['index.html'] + b'<!-- new base -->')
        create.save_button.emit('clicked')
        self.wait(lambda: create.reload_required and not create.building)
        self.assertIsNone(create.approval)
        self.assertIsNone(create.candidate)
        self.assertEqual(c.entry.get_text(), 'Make the apples blue')
        self.assertIn('Reload the game', c.status.get_label())
        self.assertEqual(manifest.read_bytes(), before)
        self.assertEqual(list(snake.files.parent.iterdir()), [snake.files])

    @unittest.skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires an untiled 320 × 405 window')
    def test_time_machine_geometry_keyboard_and_theme(self):
        for size in ((320, 405), (875, 690)):
            with self.subTest(size=size):
                self.review_geometry(size)

    def review_geometry(self, size):
        from kid_agent.games.catalog import Approval, DirectChange
        from kid_agent.games.files import FileBroker, snapshot
        from tests.gui_acceptance import BLUE, BLUE_HTML
        settings = Gtk.Settings.get_default()
        style = Adw.StyleManager.get_default()
        if os.environ.get('ADW_DEBUG_HIGH_CONTRAST') == '1':
            self.assertTrue(style.get_high_contrast())
        self.addCleanup(setattr, settings.props, 'gtk_font_name', settings.props.gtk_font_name)
        self.addCleanup(style.set_color_scheme, style.get_color_scheme())
        settings.props.gtk_font_name = 'Sans 16'
        original = Window.__init__
        self.window.quit()

        def configure(w, app):
            original(w, app)
            w.set_default_size(*size)

        with patch.object(Window, '__init__', configure):
            self.open_window()
        w, create = self.window, self.window.create
        self.client_size(*size)
        snake, = w.catalog.projects(kept_only=True)[0]
        approval = Approval.bind(snake, snapshot(snake.files), MODEL, DirectChange(BLUE))
        files = {**snapshot(snake.files), 'index.html': BLUE_HTML.encode()}
        long_note = 'I made the bright blue apples easier to see in the dark garden. Yay!'
        saved = snake if snapshot(snake.files) == files else w.catalog.keep(approval, files, message=long_note)
        create.select(saved)
        self.wait(lambda: create.game == saved and create.history_button.get_width() > 0)
        self.assertEqual((w.get_width(), w.get_height()), size)
        for theme in (Adw.ColorScheme.FORCE_LIGHT, Adw.ColorScheme.FORCE_DARK):
            style.set_color_scheme(theme)
            self.assertTrue(create.history_button.grab_focus())
            create.history_button.activate()
            self.wait(lambda: any(isinstance(x, Gtk.ListBox) and x.get_mapped() and x.get_height() > 0
                                  for x in descendants(create.history_panel)))
            rows = next(x for x in descendants(create.history_panel) if isinstance(x, Gtk.ListBox))
            first = rows.get_row_at_index(0).get_child()
            restore = next(x for x in descendants(create.history_panel) if isinstance(x, Gtk.Button)
                           and (x.get_label() or '').startswith('Bring back'))
            self.assertFalse(first.get_active())
            self.assertFalse(restore.get_sensitive(), restore.get_label())
            self.assertLessEqual(create.history_popover.get_width(), 320)
            self.assertLessEqual(create.history_popover.get_height(), 405)
            self.assertGreaterEqual(first.get_child().get_layout().get_line_count(), 3)
            self.assertTrue(first.grab_focus())
            w.set_focus_visible(True)
            self.assertTrue(first.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)
            second = rows.get_row_at_index(1).get_child()
            self.assertTrue(rows.child_focus(Gtk.DirectionType.DOWN))
            self.assertIs(w.get_focus(), second)
            if not second.get_active():
                second.activate()
            self.assertTrue(restore.get_sensitive())
            self.assertTrue(create.history_panel.child_focus(Gtk.DirectionType.TAB_FORWARD))
            self.assertIs(w.get_focus(), restore)
            create.history_popover.popdown()
            self.wait(lambda: not create.history_popover.get_mapped())
            self.assertEqual(w.catalog.read(saved.id)[0], saved)

        create.approval = Approval.bind(saved, files, MODEL, DirectChange('Make the apples red'))
        broker = FileBroker(snapshot(snake.files), card=create.approval.card)
        broker.call('submit_preview', {'commit_note': 'Made the apples red'})
        create.candidate = broker.candidate
        create.conversation.locked = True
        create.conversation.update()
        create.preview_controls()
        self.wait(lambda: create.save_button.get_width() > 0)
        discard = next(x for x in descendants(create.plan_area) if isinstance(x, Gtk.Button) and x.get_label() == 'Discard changes')
        self.assertFalse(create.save_button.get_sensitive())
        self.assertTrue(discard.get_sensitive())
        self.assertTrue(create.note_entry.grab_focus())
        self.assertTrue(create.note_entry.has_focus() or w.get_focus().is_ancestor(create.note_entry))
        create.tried = True
        create.update_preview_buttons()
        for action in (create.save_button, create.ask_button, discard):
            self.assertTrue(action.has_css_class('question-pill'))
            bounds = action.compute_bounds(create.plan_area)[1]
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), create.plan_area.get_width())
        self.assertTrue(create.plan_area.child_focus(Gtk.DirectionType.TAB_FORWARD))
        self.assertIs(w.get_focus(), create.save_button)
        self.assertTrue(create.plan_area.child_focus(Gtk.DirectionType.TAB_FORWARD))
        self.assertIs(w.get_focus(), create.ask_button)
        self.assertTrue(create.plan_area.child_focus(Gtk.DirectionType.TAB_FORWARD))
        self.assertIs(w.get_focus(), discard)
        self.assertEqual((w.get_width(), w.get_height()), size)
        if size[0] == 320:
            self.assertGreater(discard.compute_bounds(w)[1].get_y(), create.save_button.compute_bounds(w)[1].get_y())
        entry, send, cancel = self.feedback()
        entry.set_text('Please change the controls.\n' * 100)
        adjust = entry.scroller.get_vadjustment()
        self.wait(lambda: adjust.get_upper() > adjust.get_page_size() > 0)
        self.assertLessEqual(entry.get_width(), size[0])
        self.assertTrue(send.is_sensitive() and cancel.get_mapped())
        cancel.emit('clicked')
        self.wait(lambda: create.feedback_dialog is None and create.ask_button.has_focus())
        if os.environ.get('KID_GTK_KEYS') == '1':
            press = native_keys(self)
            with patch.object(create, '_build') as build:
                entry, _, _ = self.feedback()
                press('a')
                press('Return')
                press('b')
                self.wait(lambda: entry.get_text() == 'a\nb')
                press('Escape')
                self.wait(lambda: create.feedback_dialog is None and create.ask_button.has_focus())
                build.assert_not_called()
                entry, _, _ = self.feedback()
                entry.set_text('Keep the blue apples')
                press('Control_L', 'Return')
                self.wait(lambda: create.feedback_dialog is None)
                build.assert_called_once()
                self.assertIs(build.call_args.kwargs['preview'], create.candidate)

    def test_time_machine_guided_review_copy_retry_cancel_and_restore(self):
        from kid_agent.games.catalog import GameCatalog
        from kid_agent.games.files import snapshot
        from tests.gui_acceptance import BLUE, BLUE_HTML, text_content
        from tests.test_core import PLAN
        from dataclasses import asdict, replace
        w, create = self.window, self.window.create
        c = create.conversation
        snake, = w.catalog.projects(kept_only=True)[0]
        data = snake.files.parent.parent
        original = snapshot(snake.files)
        edited = 'My blue apples! <blue> & 🍎'
        plan = asdict(replace(PLAN, title=snake.title, goal=snake.goal, controls=snake.controls,
                              changes='Use a blue fill for the apples.'))

        def reply(body, _):
            names = {t['function']['name'] for t in body['tools']}
            if body['messages'][-1]['role'] == 'tool':
                return 'Look for a blue apple.', []
            if 'offer_plan' in names:
                return '', [('offer_plan', plan)]
            submit = next(t['function']['parameters'] for t in body['tools'] if t['function']['name'] == 'submit_preview')
            prompt = text_content(body['messages'][-1]['content'])
            if prompt.endswith('Add a garden title'):
                self.assertIn('Use a blue fill', prompt)
                self.assertNotIn(edited, prompt)
                return '', [('submit_preview', {'title': 'Garden'})]
            self.assertEqual(set(submit['properties']), {'commit_note'})
            self.assertIn('Use a blue fill', prompt)
            return '', [('write_file', {'path': 'index.html', 'text': BLUE_HTML}),
                        ('submit_preview', {'commit_note': 'Made the apples blue'})]

        source, requests = self.scope.enter_context(provider(reply))
        self.scope.enter_context(patch.dict(os.environ, PI_CODING_AGENT_DIR=str(source)))
        w.set_preferences(Preferences(planner=MODEL, builder=MODEL))
        create.select(snake)
        self.wait(c.direct_button.get_mapped)
        c.entry.set_text(BLUE)
        c.send()
        self.wait(lambda: create.plan is not None and not c.busy)
        create.make()
        self.wait(lambda: create.candidate is not None and create.try_button.get_mapped())
        self.assertFalse((data / 'history.git').exists())
        self.assertEqual(create.note_entry.get_text(), 'Made the apples blue')
        self.assertFalse(create.save_button.get_sensitive())
        create.note_entry.set_text(edited)
        c.stack.set_visible_child_name('pi')
        c.stack.set_visible_child_name('answer')
        self.assertEqual(create.note_entry.get_text(), edited)
        self.assertFalse(create.save_button.get_sensitive())

        def response(value):
            dialog = w.get_visible_dialog()
            label = dialog.get_response_label(value)
            next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == label).emit('clicked')
            self.wait(lambda: w.get_visible_dialog() is None)

        create.revise()
        self.assertEqual(w.get_visible_dialog().get_response_label('cancel'), 'Keep preview')
        self.assertEqual(w.get_visible_dialog().get_default_response(), 'cancel')
        response('cancel')
        self.assertEqual(create.note_entry.get_text(), edited)
        preview = create.candidate
        entry, send, _ = self.feedback()
        entry.set_text('Add a garden title')
        send.emit('clicked')
        self.wait(lambda: not c.busy and not create.feedback_dialog)
        self.assertIsNot(create.candidate, preview)
        self.assertEqual(create.candidate.card_changes, {'title': 'Garden'})
        self.assertEqual(create.note_text, edited)
        create.revise()
        response('yes')
        self.assertIsNone(create.candidate)
        self.assertIsNotNone(create.plan)
        self.assertFalse((data / 'history.git').exists())
        create.make()
        self.wait(lambda: create.candidate is not None and create.try_button.get_mapped())
        self.assertIsNot(preview, create.candidate)
        self.assertEqual(create.note_entry.get_text(), 'Made the apples blue')
        create.note_entry.set_text(edited)
        with w.catalog.access(snake.id, snake.revision) as playable:
            self.assertEqual(snapshot(playable.files), original)
        self.actionable(create.try_button)
        if os.environ.get('KID_REAL_TRY') == '1':
            create.try_button.emit('clicked')
            self.wait(lambda: w.player is not None)
            print('Guided preview: choose Back to games in the offline player.', flush=True)
            self.wait(lambda: create.tried, timeout=90)
        else:
            with patch.object(w, 'launch_player', side_effect=lambda files, title, focus, done: (done(0), True)[1]):
                create.try_button.emit('clicked')
        self.assertTrue(create.tried)
        with w.catalog.access(snake.id, snake.revision) as playable:
            self.assertEqual(snapshot(playable.files), original)
        self.assertEqual(create.note_entry.get_text(), edited)
        self.assertFalse((data / 'history.git').exists())
        create.note_entry.set_text('a' * 73)
        self.assertFalse(create.save_button.get_sensitive())
        create.save_button.emit('clicked')
        self.assertFalse(create.publishing)
        create.note_entry.set_text(edited)
        with patch.object(w.catalog, 'keep', side_effect=OSError('fixture disk full')):
            create.save_button.emit('clicked')
            self.wait(lambda: not create.publishing)
            self.assertIn('fixture disk full', c.status.get_label())
            self.assertEqual(create.note_entry.get_text(), edited)
            self.assertTrue(create.save_button.get_sensitive())
        create.save_button.emit('clicked')
        create.save_button.emit('clicked')
        self.wait(lambda: not create.publishing and create.game.revision != snake.revision)
        blue = create.game
        with w.catalog.access(blue.id, blue.revision) as playable:
            self.assertEqual(snapshot(playable.files)['index.html'], BLUE_HTML.encode())
        self.assertEqual(len(w.catalog.versions(blue.id, blue.revision).entries), 2)
        self.assertEqual(w.catalog.versions(blue.id, blue.revision).entries[0].message, edited)
        self.assertEqual(len(requests), 8)
        self.assertNotIn(edited, repr(requests))

        w.quit()
        self.open_window()  # Same temp library, fresh window and catalog, no conversation to restore.
        w, create = self.window, self.window.create
        self.assertIsInstance(w.catalog, GameCatalog)
        c = create.conversation
        w.stack.set_visible_child_name('play')
        self.wait(lambda: blue.id in w.play.actions and w.play.actions[blue.id].get_mapped())
        action = w.play.actions[blue.id]
        next(b for b in descendants(action.get_parent().get_parent()) if isinstance(b, Gtk.Button)
             and b.get_label() == 'Modify').emit('clicked')
        self.wait(lambda: create.game == blue and create.history_button.get_mapped())
        c.entry.set_text('Keep this unsent draft')

        def earlier():
            create.history_popover.popup()
            self.wait(lambda: any(isinstance(x, Gtk.ListBox) for x in descendants(create.history_panel)))
            rows = next(x for x in descendants(create.history_panel) if isinstance(x, Gtk.ListBox))
            first = rows.get_row_at_index(0).get_child()
            self.assertIn('Using now', first.get_child().get_label())
            self.assertIn(edited, first.get_child().get_label())
            self.assertFalse(first.get_active())
            rows.get_row_at_index(1).get_child().set_active(True)
            self.assertEqual(w.catalog.read(blue.id)[0], blue)
            return next(b for b in descendants(create.history_panel) if isinstance(b, Gtk.Button)
                        and b.get_label() == 'Bring back version 1')

        earlier().emit('clicked')
        self.assertIn('Your newer versions stay here.', w.get_visible_dialog().get_body())
        response('cancel')
        self.assertEqual(c.entry.get_text(), 'Keep this unsent draft')
        earlier().emit('clicked')
        response('yes')
        self.wait(lambda: not create.publishing and create.game.revision != blue.revision)
        self.assertEqual(create.base_files, original)
        self.assertEqual(create.game.ideas, snake.ideas)
        self.assertEqual(create.game.controls, snake.controls)
        self.assertEqual(c.entry.get_text(), 'Keep this unsent draft')
        self.assertEqual(snapshot(create.game.files), original)
        time_machine = w.catalog.versions(blue.id, create.game.revision)
        self.assertEqual([entry.message for entry in time_machine.entries],
                         ['Brought back version 1', edited, 'First playable version'])
        self.assertEqual(len(requests), 8)

    def test_create_cancel_during_materialization_cannot_dispatch_a_worker(self):
        from kid_agent.games.catalog import GameCatalog, Plan
        w, c = self.window, self.window.create
        conv = c.conversation
        w.set_preferences(Preferences(builder=MODEL))
        w.stack.set_visible_child_name('create')
        entered, release = Event(), Event()
        create_project = GameCatalog.create

        def hold(catalog, title):
            entered.set()
            release.wait(10)
            return create_project(catalog, title)

        c.plan = Plan('A tiny frog', 'Catch flies.', 'Press Space.', 'Catch one fly.', 'Add a frog.', 'Draw a green frog.')
        c.review()
        self.scope.callback(release.set)
        with patch.object(GameCatalog, 'create', hold), patch.object(conv, 'launch') as launch:
            c.make()
            c.make()
            self.wait(entered.is_set)
            self.assertIsNone(c.game)
            self.assertTrue(conv.stop_button.get_visible())
            conv.stop()
            self.assertFalse(conv.stop_button.get_visible())
            self.assertFalse(conv.busy)
            release.set()
            self.wait(lambda: not c.staging)
            launch.assert_not_called()
        self.assertIsNotNone(c.game)
        self.assertEqual(c.game.title, 'A tiny frog')
        self.assertIsNone(c.approval)
        self.assertEqual([g.id for g in w.catalog.projects()[0] if not g.kept], [c.game.id])
        self.assertEqual([g.title for g in w.catalog.projects(kept_only=True)[0]], ['Snake'])
        w.stack.set_visible_child_name('create')
        conv.entry.set_text('Keep this draft')
        conv.reset_button.emit('clicked')
        dialog = w.get_visible_dialog()
        self.assertEqual(dialog.get_heading(), 'Start over?')
        next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Start over').emit('clicked')
        self.wait(lambda: conv.entry.get_text() == '' and not dialog.get_mapped())
        self.assertIsNone(c.game)
        unfinished, = [g for g in w.catalog.projects()[0] if not g.kept]
        self.assertFalse(w.game_busy(unfinished.id))
        w.stack.set_visible_child_name('play')
        self.wait(lambda: unfinished.id in w.play.actions)
        resume = w.play.actions[unfinished.id]
        self.assertEqual(resume.get_label(), 'Continue')
        resume.emit('clicked')
        self.wait(lambda: c.game == unfinished)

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
                self.client_size(width, height)
                c.set_choices(STARTERS if not large else (STARTERS[0], 'Why are tiny water droplets able to stay in the air for so long?', STARTERS[2]))
                self.wait(lambda: (w.get_width(), w.get_height(), c.compact) == (width, height, compact))
                self.assertIs(c.composer_group.get_parent(), c.reading if compact else c.box)
                self.assertIs(c.explore_group.get_parent(), c.composer_group)
                self.assertFalse(c.answer_area.get_visible())
                self.assert_learn_title(wrapped=large)
                self.assertIs(c.reset_button.get_parent(), c.tabs.get_parent())
                self.assertLessEqual(c.tab_row.measure(Gtk.Orientation.HORIZONTAL, -1).minimum, width - 28)
                tab = c.tabs.compute_bounds(c.tab_row)[1]
                reset = c.reset_button.compute_bounds(c.tab_row)[1]
                if c.tab_row.get_orientation() == Gtk.Orientation.VERTICAL:
                    self.assertGreaterEqual(reset.get_y(), tab.get_y() + tab.get_height())
                else:
                    self.assertAlmostEqual(tab.get_y() + tab.get_height() / 2,
                                           reset.get_y() + reset.get_height() / 2, delta=1)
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

                def assert_suggestions_below(anchor, heading):
                    self.assertEqual(c.explore_heading.get_label(), heading)
                    self.assertIs(anchor.get_next_sibling(), c.explore_group)
                    parent = anchor.get_parent()
                    bounds = anchor.compute_bounds(parent)[1]
                    title = c.explore_heading.compute_bounds(parent)[1]
                    choices = c.choices.compute_bounds(parent)[1]
                    self.assertGreaterEqual(title.get_y(), bounds.get_y() + bounds.get_height())
                    self.assertGreaterEqual(choices.get_y(), title.get_y() + title.get_height())

                assert_suggestions_below(c.composer, 'Pick a question')
                c.entry.set_text('Keep this draft')
                c.show_local(LONG_ANSWER, choices=c.choice_labels, from_choice=True)
                adj = c.answer_scroll.get_vadjustment()
                self.wait(lambda: adj.get_upper() > 800)
                assert_suggestions_below(c.answer_area, 'Explore next')
                self.assertGreaterEqual(c.answer_scroll.get_height(), 100)
                self.assert_learn_title(wrapped=large)
                self.wait(lambda: abs(adj.get_value() - c.card.compute_bounds(c.reading)[1].get_y()) < 1)
                adj.set_value(adj.get_upper())
                self.assertGreater(adj.get_value(), 0)
                last = c.choices.get_last_child().compute_bounds(c.reading)[1]
                self.assertGreaterEqual(last.get_y(), adj.get_value() - 1)
                self.assertLessEqual(last.get_y() + last.get_height(), adj.get_value() + adj.get_page_size() + 1)
                if compact:
                    entry_bounds = c.composer.compute_bounds(c.reading)[1]
                    entry_bottom = entry_bounds.get_y() + entry_bounds.get_height()
                    adj.set_value(max(0, entry_bottom - adj.get_page_size()))
                    self.assertLessEqual(adj.get_value(), entry_bounds.get_y())
                    self.assertGreaterEqual(adj.get_value() + adj.get_page_size(), entry_bottom - 1)
                    self.assert_learn_title(wrapped=large)
                focused = c.choices.get_first_child().get_child()
                w.set_focus_visible(True)
                self.assertTrue(focused.grab_focus())
                self.assertTrue(focused.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)
                self.assertTrue(c.explore_group.child_focus(Gtk.DirectionType.TAB_FORWARD))
                self.assertIs(w.get_focus(), c.choices.get_child_at_index(1).get_child())
                self.assertTrue(focused.grab_focus())
                self.assertTrue(focused.activate())  # same GTK action as a keyboard activation
                self.wait(lambda: 'Settings' in c.status.get_label())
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

                # Hold a loopback reply so we can measure the terminal with the busy status visible.
                release = Event()
                def reply(*_, release=release):
                    release.wait(15)
                    return 'A readable fixture reply.', []
                requests = self.fixture(reply)
                self.scope.callback(release.set)
                c.entry.set_text('Keep this draft')
                c.choices.get_first_child().get_child().emit('clicked')
                self.wait(lambda: len(requests) == 1 and c.terminal and c.terminal.get_mapped()
                          and c.terminal.get_height() > 0)
                self.assertTrue(c.spinner.get_spinning())
                self.assertGreaterEqual(c.terminal.get_row_count(), 3)
                self.assertGreaterEqual(c.terminal.get_column_count(), 29)
                self.assert_learn_title(wrapped=large)
                c.stack.set_visible_child_name('answer')
                self.assert_learn_title(wrapped=large)
                self.assertIn(LAST, content(c))
                c.stack.set_visible_child_name('pi')
                release.set()
                self.wait(lambda: 'A readable fixture reply.' in content(c))
                self.assertEqual(len(requests), 1)
                self.assertEqual(c.entry.get_text(), 'Keep this draft')
                self.assert_learn_title(wrapped=large)
                if large:
                    tight_top = c.box.get_margin_top()
                    for view in ('create', 'play'):
                        w.stack.set_visible_child_name(view)
                        title = w.create.conversation.box.get_first_child() if view == 'create' else w.play.page.get_first_child()
                        self.wait(lambda: title.get_mapped() and title.get_width() > 0)
                        self.assertEqual(title.compute_bounds(w.stack)[1].get_y(), tight_top)
                    w.stack.set_visible_child_name('learn')
                    self.client_size(875, 690)
                    self.wait(lambda: not c.compact)
                    self.assertEqual((c.box.get_margin_top(), c.box.get_margin_bottom(), c.box.get_spacing(),
                                      c.tab_row.get_spacing()), (22, 8, 7, 6))

    @unittest.skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires a desktop without forced window tiling')
    def test_create_geometry_saved_actions_pills_and_stop(self):
        original = Window.__init__
        settings = Gtk.Settings.get_default()
        self.addCleanup(setattr, settings.props, 'gtk_font_name', settings.props.gtk_font_name)
        settings.props.gtk_font_name = 'Sans 16'
        for width, height in ((875, 690), (320, 405)):
            with self.subTest(width=width):
                self.window.quit()

                def configure(w, app):
                    original(w, app)
                    w.set_default_size(width, height)

                with patch.object(Window, '__init__', configure):
                    self.open_window()
                w, create = self.window, self.window.create
                self.client_size(width, height)
                c = create.conversation
                snake, = w.catalog.projects(kept_only=True)[0]
                create.select(snake)
                self.wait(lambda: c.direct_button.get_width() > 0)
                self.assertEqual((w.get_width(), w.get_height()), (width, height))
                first = create.first_idea
                self.wait(lambda: w.get_focus() is first, 'The first saved-game idea did not receive focus')
                self.assertTrue(create.idea_pills.child_focus(Gtk.DirectionType.TAB_FORWARD))
                second = create.idea_pills.get_child_at_index(1).get_child()
                self.assertEqual(w.get_focus(), second)
                self.assertTrue(create.idea_pills.child_focus(Gtk.DirectionType.TAB_FORWARD))
                third = create.idea_pills.get_child_at_index(2).get_child()
                self.assertEqual(w.get_focus(), third)
                if width == 320:
                    self.assertGreater(third.compute_bounds(create.idea_pills)[1].get_y(),
                                       first.compute_bounds(create.idea_pills)[1].get_y())
                entry = c.entry.scroller.compute_bounds(c.composer)[1]
                actions = c.action_row.compute_bounds(c.composer)[1]
                plan, direct = (b.compute_bounds(c.action_row)[1] for b in (c.send_button, c.direct_button))
                if width == 320:
                    self.assertEqual(entry.get_width(), c.composer.get_width())
                    self.assertGreaterEqual(actions.get_y(), entry.get_y() + entry.get_height())
                else:
                    self.assertGreaterEqual(actions.get_x(), entry.get_x() + entry.get_width())
                self.assertEqual(plan.get_width(), direct.get_width())
                self.assertEqual(plan.get_x(), direct.get_x())
                self.assertGreaterEqual(direct.get_y(), plan.get_y() + plan.get_height())
                self.assertLessEqual(direct.get_x() + direct.get_width(), c.action_row.get_width())
                c.set_saved_edit(saved=True, guided=True)
                c.show_local('What should your snake collect?', choices=('Collect a chain of bright green stars as you go',
                                                                         'Hop between lily pads'))
                pill = c.choices.get_first_child().get_child()
                self.wait(lambda: pill.get_width() > 0)
                y = lambda widget: widget.compute_bounds(c.reading)[1].get_y()
                self.assertGreaterEqual(y(c.choice_heading), y(c.answer_area) + c.answer_area.get_height())
                self.assertLess(y(c.choice_heading), y(c.choices))
                self.assertTrue(pill.grab_focus())
                w.set_focus_visible(True)
                self.assertTrue(pill.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE)
                if width == 320:
                    self.assertGreater(pill.get_child().get_layout().get_line_count(), 1)
                c.start(status='Pi is working…')
                self.wait(lambda: c.stop_button.get_mapped() and c.stop_button.get_height() > 0)
                self.assertIs(w.get_focus(), c.stop_button)
                stop = c.stop_button.compute_bounds(w)[1]
                self.assertLessEqual(stop.get_y() + stop.get_height(), height)
                c.stop_button.emit('clicked')
                self.assertFalse(c.busy)

    def test_refused_start_unknown_rejection_and_render_failure(self):
        c = self.learn
        self.window.set_preferences(Preferences())
        self.assertFalse(c.answer_area.get_visible())
        before = c.choice_labels
        c.entry.set_text('An unrelated draft')
        c.choices.get_first_child().get_child().emit('clicked')
        self.assertIn('Settings', c.status.get_label())
        self.assertEqual(c.entry.get_text(), 'An unrelated draft')
        self.assertEqual(c.choice_labels, before)
        c.entry.set_text(QUESTION)
        c.entry.emit('activate')
        self.assertEqual(c.stack.get_visible_child_name(), 'answer')
        self.assertFalse(c.spinner.get_spinning())
        self.assertEqual(c.entry.get_text(), QUESTION)
        self.assertIsNone(c.bridge)
        self.window.set_preferences(Preferences(tutor=MODEL))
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
