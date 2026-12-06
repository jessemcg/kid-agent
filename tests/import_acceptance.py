"""Local GTK + loopback Pi import acceptance, with temporary data and fixture GitHub."""
from pathlib import Path
from threading import Event
from unittest import TestCase, main, skipUnless
from unittest.mock import patch
import os

from tests import conversation_acceptance as con
from tests.local_provider import MODEL
from tests.test_import import BATCH, CARD, LINK, REPORT, REPAIR, SVG, Fixture
from kid_agent.agent.pi import trusted_agent
from kid_agent.games.files import IMPORT_CREDITS, snapshot
from kid_agent.games.import_game import ImportBuild, MANUAL
from kid_agent.settings import Preferences
from kid_agent.ui import create as ui
from gi.repository import Gtk

PACKAGE = trusted_agent() / 'npm/node_modules/@agent-sh/computer-use-linux'


def success(_body, seq):
    return {
        1: ('', [('list_source_files', {})]),
        2: ('', [('read_source_text', {'path': 'web/launch.html'})]),
        3: ('', [('stage_source_files', {'files': BATCH})]),
        4: ('', [('replace_text', REPAIR), ('set_cover', {'svg': SVG})]),
        5: ('', [('submit_preview', CARD | REPORT)]),
    }.get(seq, ('The game is ready for Try.', []))


class ImportAcceptance(TestCase):
    setUp = con.ConversationAcceptance.setUp
    open_window = con.ConversationAcceptance.open_window
    client_size = con.ConversationAcceptance.client_size
    actionable = con.ConversationAcceptance.actionable
    wait = con.ConversationAcceptance.wait
    fixture = con.ConversationAcceptance.fixture

    def create_page(self, reply=success, fixture=None, *, desktop=False):
        self.window.stack.set_visible_child_name('create')
        create = self.window.create
        conv = create.conversation
        self.wait(conv.entry.get_mapped)
        requests = self.fixture(reply, reasoning=True)
        self.window.set_preferences(Preferences(builder=MODEL, builder_thinking='medium'))
        if desktop:
            target = Path(os.environ['PI_CODING_AGENT_DIR']) / 'npm/node_modules/@agent-sh/computer-use-linux'
            target.parent.mkdir(parents=True)
            (PACKAGE / 'pi/extension/index.ts').stat()
            target.symlink_to(PACKAGE.resolve(), target_is_directory=True)
        fixture = fixture or Fixture()
        jobs = []
        def broker(link, playtest):
            job = ImportBuild(link, playtest, make_source=fixture.source)
            jobs.append(job)
            return job
        self.scope.enter_context(patch.object(ui, 'ImportBuild', side_effect=broker))
        return create, conv, requests, fixture, jobs

    def unchanged(self):
        self.assertFalse(list(self.window.catalog.root.glob('[0-9a-f]' * 32)))

    def test_link_uses_selected_builder_save_retry_and_ordinary_modify(self):
        create, conv, requests, fixture, jobs = self.create_page()
        self.assertIn('Type a game idea or paste a GitHub link', create.prompt.get_label())
        conv.entry.set_text(LINK)
        self.window.stack.set_visible_child_name('learn')
        self.window.stack.set_visible_child_name('create')
        conv.entry.emit('activate')
        self.assertIn('Use Import game', conv.status.get_label())
        self.assertEqual(conv.entry.get_text(), LINK)
        conv.entry.set_text(LINK + '/tree/main')
        conv.import_button.emit('clicked')
        self.assertIn('Paste a public GitHub', conv.status.get_label())
        conv.entry.set_text(LINK)
        self.window.set_preferences(Preferences())
        conv.import_button.emit('clicked')
        self.assertIn('Choose a Game builder', conv.status.get_label())
        self.assertFalse(jobs or requests or fixture.calls)
        self.unchanged()
        self.window.set_preferences(Preferences(builder=MODEL, builder_thinking='medium'))
        conv.import_button.emit('clicked')
        conv.import_button.emit('clicked')
        self.wait(lambda: bool(create.import_review), 'Import did not reach review')
        self.assertEqual(len(jobs), 1)
        self.assertEqual(len(requests), 6)
        self.assertTrue(all(req.get('reasoning_effort') == 'medium' for req in requests))
        tools = {x['function']['name'] for x in requests[0]['tools']}
        self.assertTrue({'stage_source_files', 'replace_text'} <= tools)
        self.assertFalse({'offer_plan', 'open_playtest', 'search_topic'} & tools)
        labels = [x.get_label() for x in con.descendants(create.plan_area) if isinstance(x, Gtk.Label)]
        self.assertIn(MANUAL, labels)
        self.assertTrue(any(LINK in line for line in labels))
        self.assertFalse(conv.import_button.get_visible())
        self.assertFalse(create.save_button.get_sensitive())
        self.unchanged()
        create.save_button.emit('clicked')
        self.unchanged()
        preview = dict(create.candidate.files)
        if os.getenv('KID_IMPORT_INTERACTIVE') == '1':
            create.try_it(create.try_button)
            self.wait(lambda: self.window.player, 'Manual preview did not open')
            print(f'Manual Try player PID {self.window.player.process.pid}: plant a seed, restart, and return.', flush=True)
            self.wait(lambda: create.tried, 'Manual preview did not complete', timeout=120)
        else:
            # Deterministic UI gating, including unsuccessful return. The separate
            # desktop test drives the real game, and interactive mode drives Try.
            with patch.object(self.window, 'launch_player', side_effect=lambda f, t, s, done: (done(-1), True)[1]):
                create.try_it(create.try_button)
            self.assertFalse(create.save_button.get_sensitive())
            def tried(files, _title, _focus, done):
                self.assertEqual(files, preview)
                done(0)
                return True
            with patch.object(self.window, 'launch_player', side_effect=tried):
                create.try_it(create.try_button)
        self.assertTrue(create.save_button.get_sensitive())
        self.unchanged()
        with patch('kid_agent.games.catalog._rename_new', side_effect=OSError('fixture disk full')):
            create.keep()
            self.wait(lambda: 'disk full' in conv.status.get_label())
        self.unchanged()
        self.assertTrue(create.save_button.get_sensitive())
        create.keep()
        create.keep()
        self.wait(lambda: bool(create.game and create.game.kept))
        self.assertEqual(snapshot(create.game.files), preview)
        self.assertIn(IMPORT_CREDITS, preview)
        self.assertTrue(create.history_button.get_visible() and create.files_button.get_visible())
        self.assertFalse(conv.import_button.get_visible())
        self.assertEqual(conv.send_button.get_label(), 'Plan it')
        self.assertEqual(len(requests), 6)

    def test_stop_during_fetch_and_builder_change_before_dispatch(self):
        started, release = Event(), Event()
        self.addCleanup(release.set)

        class PausingFixture(Fixture):
            def __call__(self, host, path, cap, deadline, canceled):
                started.set()
                assert canceled.wait(8)
                assert release.wait(5)
                return b'{}'

        create, conv, requests, _, jobs = self.create_page(fixture=PausingFixture())
        conv.entry.set_text(LINK)
        with patch.object(ui, 'background') as paused:
            conv.import_button.emit('clicked')
            fn, done = paused.call_args.args
        self.window.set_preferences(Preferences(builder=MODEL, builder_thinking='high'))
        done(fn(), None)
        self.assertIn('selection changed', conv.status.get_label())
        self.assertFalse(requests)
        self.assertTrue(jobs[0].source.canceled.is_set())
        self.assertEqual(conv.entry.get_text(), LINK)
        conv.import_button.emit('clicked')
        self.wait(started.is_set, 'No source request')
        conv.stop()
        self.assertTrue(jobs[-1].source.canceled.is_set())
        self.assertEqual(conv.entry.get_text(), LINK)
        self.assertFalse(conv.busy or create.candidate)
        release.set()
        self.unchanged()

    @skipUnless((PACKAGE / 'pi/extension/index.ts').is_file(), 'requires the installed Linux Computer Use extension')
    def test_stop_during_player_and_known_broken_decline(self):
        def reply(body, seq):
            if seq <= 4:
                return success(body, seq)
            if seq == 5:
                return '', [('open_playtest', {})]
            return 'This was stopped.', []
        create, conv, requests, _, jobs = self.create_page(reply, desktop=True)
        pending, release = Event(), Event()
        self.addCleanup(release.set)
        original = ui.BuildPlaytest.open
        def play(test, files):
            target = original(test, files)
            pending.set()
            release.wait(8)
            return target
        with patch.object(ui.BuildPlaytest, 'open', play):
            conv.entry.set_text(LINK)
            conv.import_button.emit('clicked')
            self.wait(pending.is_set, 'Import did not start real player')
            conv.stop()
            self.assertTrue(jobs[0].playtest.closed)
            self.assertIsNone(jobs[0].playtest.player)
            self.assertFalse(conv.busy)
            release.set()
        self.unchanged()
        with patch.dict(os.environ, PI_CODING_AGENT_DIR=os.environ['PI_CODING_AGENT_DIR']):
            # A separate loopback session reports an unsuitable/known-broken game.
            requests = self.fixture(lambda _b, n: ('', [('decline_import', {'reason': 'This game starts but the controls do not work.'})])
                                    if n == 1 else ('I could not import this game.', []))
            self.window.set_preferences(Preferences(builder=MODEL))
            conv.import_button.emit('clicked')
            self.wait(lambda: 'controls do not work' in conv.status.get_label())
            self.assertFalse(create.candidate)
            self.assertEqual(len(requests), 2)
        self.unchanged()

    @skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires a desktop without forced window tiling')
    def test_compact_geometry_and_keyboard_focus(self):
        original = con.Window.__init__
        settings = Gtk.Settings.get_default()
        self.addCleanup(setattr, settings.props, 'gtk_font_name', settings.props.gtk_font_name)
        settings.props.gtk_font_name = 'Sans 16'
        for size in ((875, 690), (320, 405)):
            self.window.quit()
            def configure(window, app):
                original(window, app)
                window.set_default_size(*size)
            with patch.object(con.Window, '__init__', configure):
                self.open_window()
            self.client_size(*size)
            self.window.stack.set_visible_child_name('create')
            conv = self.window.create.conversation
            conv.entry.set_text(LINK)
            self.actionable(conv.import_button)
            self.assertEqual((self.window.get_width(), self.window.get_height()), size)
            def bounds(widget):
                ok, rect = widget.compute_bounds(conv.composer)
                self.assertTrue(ok)
                return rect
            entry, send, import_button = (bounds(x) for x in (conv.entry, conv.send_button, conv.import_button))
            self.assertAlmostEqual(send.get_y(), import_button.get_y(), delta=2)
            self.assertLess(send.get_x(), import_button.get_x())
            if size[0] == 320:
                self.assertGreaterEqual(entry.get_width(), conv.composer.get_width() - 1)
                self.assertGreater(send.get_y(), entry.get_y())
            else:
                self.assertLess(entry.get_x(), send.get_x())
            conv.entry.grab_focus()
            self.assertTrue(conv.composer.child_focus(Gtk.DirectionType.TAB_FORWARD))
            self.assertIs(self.window.get_focus(), conv.send_button)
            self.assertTrue(conv.composer.child_focus(Gtk.DirectionType.TAB_FORWARD))
            self.assertIs(self.window.get_focus(), conv.import_button)

        create, conv, _, _, _ = self.create_page()
        conv.import_button.emit('clicked')
        self.assertIs(self.window.get_focus(), conv.stop_button)
        self.wait(lambda: bool(create.import_review))
        self.wait(create.try_button.get_mapped)
        self.assertEqual(self.window.get_width(), 320)
        self.assertFalse(create.save_button.get_sensitive())
        self.assertTrue(create.try_button.grab_focus())
        discard = next(b for b in con.descendants(create.plan_area) if isinstance(b, Gtk.Button)
                       and b.get_label() == 'Discard import')
        visited = []
        for _ in range(12):
            if self.window.get_focus() is discard:
                break
            self.window.child_focus(Gtk.DirectionType.TAB_FORWARD)
            focus = self.window.get_focus()
            visited.append(focus.get_label() if isinstance(focus, Gtk.Button) else type(focus).__name__)
        self.assertIs(self.window.get_focus(), discard, visited)
        discard.emit('clicked')
        dialog = self.window.get_visible_dialog()
        self.assertEqual(dialog.get_heading(), 'Discard import?')
        next(b for b in con.descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == 'Discard import').emit('clicked')
        self.wait(lambda: not create.candidate and conv.import_button.get_mapped())
        self.unchanged()


if __name__ == '__main__':
    main()
