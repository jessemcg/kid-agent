"""Local GTK + loopback Pi import acceptance, with temporary data and fixture GitHub."""
from pathlib import Path
from threading import Event
from unittest import TestCase, main, skipUnless
from unittest.mock import patch
import os

from tests import conversation_acceptance as con
from tests.local_provider import MODEL
from tests.test_import import BATCH, CARD, COMMIT, LINK, REPORT, REPAIR, SVG, Fixture
from kid_agent.agent.pi import PERSIST_DESKTOP, trusted_agent
from kid_agent.games.catalog import Approval, Plan
from kid_agent.games.files import Candidate, IMPORT_CREDITS, snapshot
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
    }.get(seq, ('The game is ready for Play.', []))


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

    def test_native_create_keys_never_import_a_link(self):
        press = con.native_keys(self)
        _create, conv, requests, fixture, jobs = self.create_page()
        conv.entry.grab_focus()
        keys_for = {':': ('Shift_L', 'semicolon'), '/': ('slash',), '.': ('period',), '-': ('minus',)}
        with patch.object(conv, 'submit_callback', wraps=conv.submit_callback) as submit:
            for char in LINK:
                press(*keys_for.get(char, (char,)))
            self.wait(lambda: conv.entry.get_text() == LINK)
            submit.assert_not_called()
            conv.entry.set_text('')
            conv.entry.get_clipboard().set(LINK)
            press('Control_L', 'v')
            self.wait(lambda: conv.entry.get_text() == LINK)
            press('Return')
            self.wait(lambda: conv.entry.get_text() == LINK + '\n')
            submit.assert_not_called()
            self.assertFalse(conv.busy or jobs or requests or fixture.calls)
            press('Control_L', 'Return')
            self.wait(lambda: 'Use Import game' in conv.status.get_label())
            submit.assert_called_once_with(LINK)
            self.assertEqual(conv.entry.get_text(), LINK + '\n')
            self.assertFalse(conv.busy or jobs or requests or fixture.calls)
        for keys, target in ((('Tab',), conv.send_button), (('Tab',), conv.import_button),
                             (('Shift_L', 'Tab'), conv.send_button)):
            press(*keys)
            self.wait(lambda: self.window.get_focus() is target, f'{keys}: expected {target.get_label()}', timeout=4)
        conv.entry.get_clipboard().set_content(None)
        self.unchanged()

    def unchanged(self):
        self.assertFalse(list(self.window.catalog.root.glob('[0-9a-f]' * 32)))

    def test_link_uses_selected_builder_save_retry_and_ordinary_modify(self):
        create, conv, requests, fixture, jobs = self.create_page()
        self.assertIn('Type a game idea or paste a GitHub link', create.prompt.get_label())
        conv.entry.set_text(LINK)
        self.window.stack.set_visible_child_name('learn')
        self.window.stack.set_visible_child_name('create')
        conv.send_button.emit('clicked')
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
        with patch('kid_agent.games.catalog._rename_new', side_effect=OSError('fixture disk full')):
            conv.import_button.emit('clicked')
            conv.import_button.emit('clicked')
            self.wait(lambda: 'disk full' in conv.status.get_label())
        self.assertEqual(len(jobs), 1)
        self.assertEqual(len(requests), 6)
        self.assertTrue(all(req.get('reasoning_effort') == 'medium' for req in requests))
        tools = {x['function']['name'] for x in requests[0]['tools']}
        self.assertTrue({'stage_source_files', 'replace_text'} <= tools)
        self.assertFalse({'offer_plan', 'open_playtest', 'search_topic'} & tools)
        self.unchanged()
        pending = create.first_save
        self.assertTrue(self.window.game_busy(create.build_project))
        preview = dict(pending.imported.candidate.files)
        network = list(fixture.calls)
        retry = next(b for b in con.descendants(create.plan_area) if isinstance(b, Gtk.Button)
                     and b.get_label() == 'Retry saving')
        catalog, play = self.window.catalog, self.window.play
        with patch.object(self.window, 'launch_player') as launch:
            retry.emit('clicked')
            retry.emit('clicked')
            self.wait(lambda: 'is saved' in conv.status.get_label())
            saved, = [game for game in catalog.projects(kept_only=True)[0] if game.title == CARD['title']]
            self.wait(lambda: saved.id in play.actions and self.window.get_focus() is play.actions[saved.id])
            launch.assert_not_called()
        self.assertEqual(snapshot(saved.files), preview)
        self.assertIn(IMPORT_CREDITS, preview)
        self.assertEqual(fixture.calls, network)
        self.assertEqual(len(requests), 6)
        self.assertFalse(self.window.game_operations)
        details = next(x for x in con.descendants(play.completion) if isinstance(x, Gtk.Expander))
        details.set_expanded(True)
        labels = [x.get_label() for x in con.descendants(play.completion) if isinstance(x, Gtk.Label)]
        self.assertIn(MANUAL, labels)
        self.assertIn(f'Source: {LINK}', labels)
        self.assertIn(f'Commit: {COMMIT}', labels)
        self.assertIn('License: MIT', labels)
        if os.getenv('KID_IMPORT_INTERACTIVE') == '1':
            play.actions[saved.id].emit('clicked')
            self.wait(lambda: self.window.player, 'Saved player did not open')
            print('Saved game: plant a seed, restart, and return with Back to games.', flush=True)
            self.wait(lambda: not self.window.player and not self.window.launching, timeout=120)
            self.assertIs(self.window.get_focus(), play.actions[saved.id])
        self.window.create.select(saved)
        self.wait(conv.direct_button.get_mapped)
        self.assertTrue(create.history_button.get_visible() and create.files_button.get_visible())
        self.assertEqual(conv.send_button.get_label(), 'Plan it')

    def test_stop_after_submission_does_not_save(self):
        self.check_interrupted_submission(disconnect=False)

    def test_disconnect_after_submission_does_not_save(self):
        self.check_interrupted_submission(disconnect=True)

    def check_interrupted_submission(self, *, disconnect):
        waiting, release = Event(), Event()
        self.addCleanup(release.set)

        def reply(body, seq):
            if seq == 6:
                waiting.set()
                assert release.wait(10)
            return success(body, seq)

        create, conv, _, _, jobs = self.create_page(reply)
        conv.entry.set_text(LINK)
        conv.import_button.emit('clicked')
        self.wait(waiting.is_set)
        self.assertTrue(jobs[0].preview)
        self.unchanged()
        if disconnect:
            self.assertIsNotNone(conv.pid)
            conv._kill(conv.pid)  # Kill only this fixture process before its final reply.
            self.wait(lambda: not conv.busy)
        else:
            conv.stop()
        release.set()
        self.assertFalse(conv.busy or create.first_save or self.window.game_operations)
        self.unchanged()

    def test_save_while_navigating_away_does_not_steal_focus(self):
        from kid_agent.games.catalog import GameCatalog
        started, release = Event(), Event()
        self.addCleanup(release.set)
        original = GameCatalog.save_import

        def hold(catalog, *args, **kwargs):
            started.set()
            assert release.wait(10)
            return original(catalog, *args, **kwargs)

        create, conv, _, _, _ = self.create_page()
        with patch.object(GameCatalog, 'save_import', hold):
            conv.entry.set_text(LINK)
            conv.import_button.emit('clicked')
            self.wait(started.is_set)
            self.assertTrue(create.publishing and self.window.game_busy(create.build_project))
            self.assertTrue(self.window.close_requested())
            self.window.stack.set_visible_child_name('learn')
            entry = self.window.learn.conversation.entry
            entry.grab_focus()
            release.set()
            self.wait(lambda: not create.publishing)
        self.assertEqual(self.window.stack.get_visible_child_name(), 'learn')
        self.assertTrue(entry.has_focus() or self.window.get_focus().is_ancestor(entry))
        self.assertFalse(self.window.player or self.window.play.reveal_request)
        self.window.stack.set_visible_child_name('play')
        self.wait(lambda: any(item[0][0].title == CARD['title'] for item in self.window.play.rows.values()))

    @skipUnless((PACKAGE / 'pi/extension/index.ts').is_file(), 'requires the installed Linux Computer Use extension')
    def test_denied_desktop_test_does_not_block_import_or_claim_gameplay(self):
        def reply(body, seq):
            if seq <= 4:
                return success(body, seq)
            if seq == 5:
                return '', [('open_playtest', {})]
            if seq == 6:
                self.assertIn('Fixture desktop test denied', str(body['messages'][-1]['content']))
                return '', [('submit_preview', CARD | {'test_status': 'manual', 'test_result': MANUAL})]
            return 'Ready for Play.', []

        create, conv, requests, _, jobs = self.create_page(reply, desktop=True)
        self.window.set_preferences(Preferences(builder=MODEL, remember_create_desktop=True))

        def denied(_files):
            self.assertEqual(conv.bridge.env.get(PERSIST_DESKTOP), '1')
            raise PermissionError('Fixture desktop test denied')

        with patch.object(ui.BuildPlaytest, 'open', side_effect=denied):
            conv.entry.set_text(LINK)
            conv.import_button.emit('clicked')
            self.wait(lambda: 'is saved' in conv.status.get_label())
        self.assertEqual(len(requests), 7)
        self.assertEqual(jobs[0].preview.test_result, MANUAL)
        self.assertFalse(jobs[0].preview.observed or create.publishing or self.window.player)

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

    def reopen_sized(self, size):
        original = con.Window.__init__
        self.window.quit()
        def configure(window, app):
            original(window, app)
            window.set_default_size(*size)
        with patch.object(con.Window, '__init__', configure):
            self.open_window()
        self.client_size(*size)

    @skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires a desktop without forced window tiling')
    def test_compact_geometry_and_keyboard_focus(self):
        settings = Gtk.Settings.get_default()
        self.addCleanup(setattr, settings.props, 'gtk_font_name', settings.props.gtk_font_name)
        for size, font in (((875, 690), 'Sans 11'), ((320, 405), 'Sans 16')):
            settings.props.gtk_font_name = font
            self.reopen_sized(size)
            self.window.stack.set_visible_child_name('create')
            conv = self.window.create.conversation
            prompt = conv.entry
            five_lines = '\n'.join(f'Line {i}' for i in range(1, 6))
            prompt.set_text(five_lines)
            self.actionable(conv.import_button)
            self.assertEqual((self.window.get_width(), self.window.get_height()), size)
            box = prompt.scroller
            vertical, horizontal = box.get_vadjustment(), box.get_hadjustment()
            bar = box.get_vscrollbar()
            def set_height():
                _, target = prompt.create_pango_layout('Mg\n' * 4 + 'Mg').get_pixel_size()
                target += prompt.get_top_margin() + prompt.get_bottom_margin() + 2
                return min(target, conv.answer_scroll.get_height() - 2) if conv.compact else target
            self.wait(lambda: box.get_height() == set_height())
            height = box.get_height()
            if not conv.compact:
                self.assertFalse(bar.get_child_visible())
                self.assertLessEqual(vertical.get_upper(), vertical.get_page_size())
            overflow = five_lines + '\n' + ('https://example.test/' + 'w' * 150 + '\n') * 8
            prompt.set_text(overflow)
            self.wait(lambda: bar.get_mapped() and vertical.get_upper() > vertical.get_page_size())
            self.assertEqual(box.get_height(), height)
            self.assertFalse(box.get_hscrollbar().get_mapped())
            self.assertLessEqual(horizontal.get_upper(), horizontal.get_page_size())
            self.assertEqual(prompt.get_text(), overflow)  # soft wrapping did not add newlines
            vertical.set_value(vertical.get_upper())
            self.assertGreater(vertical.get_value(), 0)
            vertical.set_value(0)
            buffer = prompt.get_buffer()
            buffer.place_cursor(buffer.get_start_iter())
            buffer.insert_at_cursor('Edit: ')
            self.assertEqual(prompt.get_text(), 'Edit: ' + overflow)
            prompt.set_text('A short draft')
            self.wait(lambda: not bar.get_mapped())
            self.assertEqual(box.get_height(), height)
            def bounds(widget):
                ok, rect = widget.compute_bounds(conv.composer)
                self.assertTrue(ok)
                return rect
            entry, send, import_button = (bounds(x) for x in (box, conv.send_button, conv.import_button))
            self.assertEqual(send.get_width(), import_button.get_width())
            self.assertEqual(send.get_x(), import_button.get_x())
            self.assertGreaterEqual(import_button.get_y(), send.get_y() + send.get_height())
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
            if conv.compact:
                def import_visible():
                    button = conv.import_button.compute_bounds(conv.answer_scroll)[1]
                    return button.get_y() >= 0 and button.get_y() + button.get_height() <= conv.answer_scroll.get_height()
                self.wait(import_visible, 'Focused Import game was not scrolled into view')

    @skipUnless(os.environ.get('KID_GTK_GEOMETRY') == '1', 'requires a desktop without forced window tiling')
    def test_compact_import_reveals_saved_row(self):
        from kid_agent.ui import play as play_ui
        settings = Gtk.Settings.get_default()
        self.addCleanup(setattr, settings.props, 'gtk_font_name', settings.props.gtk_font_name)
        settings.props.gtk_font_name = 'Sans 16'
        self.reopen_sized((320, 405))
        catalog, play = self.window.catalog, self.window.play
        for title in ('Almond', 'Birch', 'Fir', 'Oak', CARD['title']):
            draft = catalog.create(title)
            plan = Plan(title, CARD['goal'], CARD['controls'], 'Look for the count.', 'Make a garden.', 'Build a garden.')
            approved = Approval.bind(draft, snapshot(draft.files), MODEL, plan)
            catalog.save_first(approved, Candidate({'index.html': b'<html><p>Different game</p></html>'}, {}))
        duplicate = draft.id
        self.assertFalse(play.generation)  # The shelf has never been mapped.
        with patch.object(play_ui, 'background') as delayed:
            play.refresh()
            scan, show = delayed.call_args.args
        old = scan()
        create, conv, _, _, _ = self.create_page()
        conv.entry.set_text(LINK)
        self.actionable(conv.import_button).grab_focus()
        conv.import_button.emit('clicked')
        self.assertIs(self.window.get_focus(), conv.stop_button)
        self.wait(lambda: self.window.stack.get_visible_child_name() == 'play')
        self.assertTrue(play.queued)
        show(old, None)
        self.assertIsNot(self.window.get_focus(), play.actions[duplicate])
        saved, = [g for g in catalog.projects(kept_only=True)[0] if g.title == CARD['title'] and g.id != duplicate]
        self.wait(lambda: self.window.get_focus() is play.actions.get(saved.id) and saved.id in play.actions)
        self.wait(lambda: play.scroll.get_vadjustment().get_value() > 0, 'Saved row was not scrolled into view')
        self.assertEqual(self.window.get_width(), 320)
        self.assertIsNone(self.window.player)


if __name__ == '__main__':
    main()
