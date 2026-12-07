"""Live GTK and offline player acceptance, two local replicas and no model calls."""
import os
from pathlib import Path
import shutil
import tempfile
import threading
import traceback
from unittest.mock import patch

from kid_agent.__main__ import modules
from kid_agent.games.catalog import Approval, LIBRARY_MARKER, WAITING
from kid_agent.games.files import FileBroker, snapshot
from kid_agent.paths import config
from kid_agent.settings import Preferences
from tests.test_core import PLAN


def file_bytes(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob('*') if p.is_file()}


def run():
    modules()
    from gi.repository import Adw, Gio, GLib, Gtk
    from kid_agent.ui.window import App, Window
    from kid_agent.ui import settings as settings_ui, window as window_ui
    from kid_agent.ui.create import PendingFirstSave
    from tests.conversation_acceptance import descendants

    with tempfile.TemporaryDirectory(prefix='ka-shared-') as temporary, patch.dict(os.environ, {
        'HOME': temporary, **{f'XDG_{key}_HOME': f'{temporary}/{key.lower()}' for key in ('DATA', 'CONFIG', 'CACHE', 'STATE')},
    }), patch.object(settings_ui, 'models', return_value={}):
        temp = Path(temporary)
        app = App()
        app.set_application_id('com.mcglaw.KidAgent.SharedFixture')
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        result = 1
        loop = GLib.MainContext.default()

        def wait(condition, timeout=10):
            from time import monotonic, sleep
            end = monotonic() + timeout
            while monotonic() < end:
                while loop.pending():
                    loop.iteration(False)
                if condition():
                    return
                sleep(.01)
            raise AssertionError(f'Timeout at step {step}')

        def act(w, label):
            dialog = w.get_visible_dialog()
            assert isinstance(dialog, Adw.AlertDialog)
            next(b for b in descendants(dialog) if isinstance(b, Gtk.Button) and b.get_label() == label).emit('clicked')

        def stage(w, folder):
            w.settings()
            d = w.dialog_settings
            d.stage_folder(str(folder) if folder else '')
            d.save()
            return d

        def close_settings(w):
            obj = w.dialog_settings
            obj.dialog.force_close()
            wait(lambda: obj.closed and not w.get_visible_dialog())

        def pause_for_manual(w, d):
            flag = temp / 'continue'
            print(f'Manual narrow settings fixture ready; resume with: touch {flag}', flush=True)
            wait(flag.exists, timeout=240)
            assert not d.chooser and not d.dirty and Preferences.load() == w.preferences

        def acceptance():
            nonlocal result, step
            w = app.get_active_window()
            step = 'default and narrow native chooser'
            w.set_title('Kid Agent shared library fixture')
            w.set_default_size(320, 405)
            default = w.catalog
            snake, = default.projects()[0]
            old_default = file_bytes(default.root)
            a_root, b_root = temp / 'Jesse games', temp / 'Kelly games'
            a_root.mkdir()
            a_root.chmod(0o775)
            w.settings()
            d = w.dialog_settings
            assert not d.general_section.get_expanded()
            d.general_section.set_expanded(True)
            wait(lambda: d.folder_label.get_mapped())
            assert d.folder_label.measure(Gtk.Orientation.HORIZONTAL, -1).minimum < 280
            if os.environ.get('KID_SHARED_MANUAL') == '1':
                pause_for_manual(w, d)
            # Exercise the native response handler without leaving a live portal
            # request behind. KID_SHARED_MANUAL can also exercise the real dialog.
            with patch.object(Gtk.FileChooserNative, 'show'):
                d.choose_button.emit('clicked')
                assert d.chooser.get_action() == Gtk.FileChooserAction.SELECT_FOLDER
                d.chooser.emit('response', Gtk.ResponseType.CANCEL)
            assert d.chooser is None and not d.dirty and not (config() / 'settings.json').exists()
            d.stage_folder(str(a_root))
            assert d.dirty and not (a_root / LIBRARY_MARKER).exists()
            close_settings(w)
            assert not (a_root / LIBRARY_MARKER).exists() and w.catalog is default

            step = 'saved project and revision folder selections are refused'
            link = temp / 'linked revision'
            link.symlink_to(snake.files)
            prior = Preferences.load()
            for folder in (snake.files.parents[1], snake.files.parent, snake.files, link):
                d = stage(w, folder)
                wait(lambda: not d.saving)
                assert 'not a saved game' in d.feedback.get_label(), d.feedback.get_label()
                assert w.get_visible_dialog() == d.dialog and w.catalog is default
                assert Preferences.load() == prior and not (config() / 'settings.json').exists()
                assert file_bytes(default.root) == old_default
            close_settings(w)

            step = 'blocked changes, selection overlap, cancel and initialize'
            d = stage(w, default.root.parent)
            wait(lambda: isinstance(w.get_visible_dialog(), Adw.AlertDialog))
            act(w, 'Go back')
            wait(lambda: not d.saving)
            assert not (default.root.parent / LIBRARY_MARKER).exists()
            w.create.conversation.entry.set_text('Unsaved idea')
            d = stage(w, a_root)
            assert 'Finish or save' in d.feedback.get_label() and w.create.conversation.entry.get_text() == 'Unsaved idea'
            w.create.conversation.entry.set_text('')
            for flag in ('staging', 'publishing'):
                setattr(w.create, flag, True)
                d.save()
                assert 'Finish or close' in d.feedback.get_label()
                setattr(w.create, flag, False)
            d.save()
            wait(lambda: isinstance(w.get_visible_dialog(), Adw.AlertDialog))
            assert 'Wait for the shared folder to finish syncing instead' in w.get_visible_dialog().get_body()
            act(w, 'Go back')
            wait(lambda: not d.saving)
            assert not list(a_root.iterdir()) and w.catalog is default
            d.save()
            wait(lambda: isinstance(w.get_visible_dialog(), Adw.AlertDialog))
            act(w, 'Start library')
            wait(lambda: w.catalog.root == a_root)
            a = w.catalog
            assert Preferences.load().games_identity == a.identity
            close_settings(w)
            shutil.copytree(a_root, b_root)

            step = 'Create first save, real shelf Play and Commit on A'
            w.stack.set_visible_child_name('create')
            create = w.create
            draft = a.create(PLAN.title)
            create.select(draft)
            wait(lambda: create.game == draft and not create.opening)
            files = {'index.html': b'<html><main>Frog pond<img src="assets/cover.png"></main></html>'}
            broker = FileBroker(files, first_build=True)
            broker.call('set_cover', {'svg': '<svg><circle cx="160" cy="120" r="90" fill="lime"/></svg>'})
            broker.call('submit_preview', {})
            approval = Approval.bind(draft, create.base_files, 'fixture/builder', PLAN)
            turn = create.conversation.start()
            assert w.begin_game(draft.id)
            create.build_project = draft.id
            create.settle_first(turn, PendingFirstSave(lambda: a.save_first(approval, broker.candidate),
                                                       w.view_epoch, w.launch_generation))
            assert w.game_busy(draft.id) and create.publishing
            wait(lambda: draft.id in w.play.actions and w.get_focus() is w.play.actions[draft.id])
            first, manifest = a.read(draft.id)
            assert first.kept and snapshot(first.files) == broker.candidate.files
            assert 'playtest' not in manifest['revisions'][first.revision]
            assert len(a.versions(first.id, first.revision).entries) == 1 and w.player is None
            w.play.actions[draft.id].emit('clicked')
            wait(lambda: w.player is not None)
            try:
                w.check_switch()
            except ValueError as exc:
                assert 'Close the game or preview' in str(exc)
            else:
                raise AssertionError('Catalog switches must be blocked during Play')
            print('Saved game: choose Back to games in the offline player.', flush=True)
            wait(lambda: not w.player and not w.launching, timeout=90)
            assert w.get_focus() is w.play.actions[draft.id]
            second_files = {**snapshot(first.files), 'index.html': files['index.html'].replace(b'Frog pond', b'Blue frog pond')}
            second = a.keep(Approval.bind(first, snapshot(first.files), 'fixture/builder', PLAN), second_files,
                            message='A blue frog pond')
            assert len(a.versions(second.id, second.revision).entries) == 2

            step = 'delayed old scan, switch and confirm stale actions stay inert'
            w.stack.set_visible_child_name('play')
            wait(lambda: second.id in w.play.actions and not w.play.in_flight)
            old_button = w.play.actions[second.id]
            old_tree = file_bytes(a_root)
            scan_entered, release = threading.Event(), threading.Event()
            real_scan = a.scan
            def delay():
                scan_entered.set()
                release.wait(12)
                return real_scan()
            with patch.object(a, 'scan', delay):
                try:
                    w.play.refresh()
                    wait(scan_entered.is_set)
                    d = stage(w, b_root)
                    wait(lambda: w.catalog.root == b_root)
                    assert w.create.game is None and not w.play.actions
                    old_button.emit('clicked')
                    assert not w.launching and not w.player
                finally:
                    release.set()
                close_settings(w)
                wait(lambda: not w.play.in_flight)
            assert not w.play.actions and w.play.poll and file_bytes(a_root) == old_tree
            b = w.catalog
            restart = Window(app)
            assert restart.catalog.root == b.root and restart.catalog.identity == b.identity
            restart.close()

            step = 'manifest before revision, then auto-arrival, art, Play and Files'
            project = b.root / second.id
            project.mkdir(mode=0o700)
            shutil.copy2(a.root / second.id / 'project.json', project)
            wait(lambda: second.id in w.play.rows, timeout=12)
            assert WAITING in w.play.rows[second.id][0][0] and second.id not in w.play.actions
            shutil.copytree(a.root / second.id, project, dirs_exist_ok=True)
            wait(lambda: second.id in w.play.actions, timeout=12)
            card = w.play.rows[second.id][1]
            wait(lambda: any(isinstance(x, Gtk.Picture) for x in descendants(card)))
            play, modify, delete = w.play.rows[second.id][2]
            play.grab_focus()
            w.play.refresh()
            wait(lambda: not w.play.in_flight)
            assert w.play.actions[second.id] is play and w.get_focus() is play
            play.emit('clicked')
            wait(lambda: w.player)
            print('Saved game from B: choose Back to games in the offline player.', flush=True)
            wait(lambda: not w.player and not w.launching, timeout=45)
            modify.emit('clicked')
            wait(lambda: create.game and create.game.revision == second.revision)
            assert not w.play.poll
            with patch.object(Gio.AppInfo, 'launch_default_for_uri', return_value=True) as launch:
                create.files_button.emit('clicked')
                wait(lambda: launch.called)
                assert launch.call_args.args[0] == create.game.files.as_uri()
            create.history_button.popup()
            wait(lambda: any(isinstance(x, Gtk.ListBox) for x in descendants(create.history_panel)))
            labels = [x.get_label() for x in descendants(create.history_panel) if isinstance(x, Gtk.Label)]
            assert any('First playable version' in label for label in labels)
            assert any('A blue frog pond' in label for label in labels)
            create.close_history()
            edited = b.keep(Approval.bind(create.game, snapshot(create.game.files), 'fixture/builder', PLAN),
                            {**second_files, 'index.html': files['index.html'].replace(b'Frog pond', b'Kelly pond')},
                            message='Kelly took a turn')
            prior = temp / 'A before delivery'
            (a.root / edited.id).rename(prior)
            shutil.copytree(project, a.root / edited.id)
            assert a.scan()[0][0].revision == edited.revision

            step = 'unfinished delivery, shared Trash and shared root failure/retry'
            w.stack.set_visible_child_name('play')
            unfinished = a.create('An unfinished game')
            shutil.copytree(a.root / unfinished.id, b.root / unfinished.id)
            wait(lambda: unfinished.id in w.play.actions, timeout=12)
            assert w.play.actions[unfinished.id].get_label() == 'Continue'
            trash_command = lambda path: path.rename(temp / 'fixture-trash')
            with patch.object(window_ui, 'trash_folder', side_effect=trash_command):
                w.play.rows[unfinished.id][2][-1].emit('clicked')
                wait(lambda: isinstance(w.get_visible_dialog(), Adw.AlertDialog))
                assert 'also removes it from the shared folder on other computers' in w.get_visible_dialog().get_body()
                act(w, 'Move to Trash')
                wait(lambda: unfinished.id not in w.play.actions)
            shutil.rmtree(a.root / unfinished.id)
            assert [g.id for g in a.scan()[0]] == [edited.id]
            removed = a.create('Deleted on A')
            shutil.copytree(a.root / removed.id, b.root / removed.id)
            wait(lambda: removed.id in w.play.actions, timeout=12)
            a.delete(removed.id, removed.revision, lambda p: p.rename(temp / 'trashed on A'))
            (b.root / removed.id).rename(temp / 'deletion received on B')
            wait(lambda: removed.id not in w.play.actions, timeout=12)
            assert edited.id in w.play.actions
            a.root.rename(temp / 'A offline')
            b.root.rename(temp / 'B offline')
            w.play.refresh()
            wait(lambda: w.play.status_key and 'Games folder unavailable' in (w.play.status_key[0] or ''))
            assert not b.root.exists() and Preferences.load().games_folder == str(b.root)
            (temp / 'B offline').rename(b.root)
            next(x for x in descendants(w.play.status) if isinstance(x, Gtk.Button) and x.get_label() == 'Retry').emit('clicked')
            wait(lambda: second.id in w.play.actions)
            (temp / 'A offline').rename(a.root)

            step = 'reset and repeatedly switch without transferring files'
            b_tree = file_bytes(b.root)
            w.settings()
            d = w.dialog_settings
            d.general_section.set_expanded(True)
            d.default_button.emit('clicked')
            d.save()
            assert w.catalog.root == default.root and not Preferences.load().games_folder
            close_settings(w)
            wait(lambda: w.play.actions and second.id not in w.play.actions)
            assert file_bytes(default.root) == old_default
            d = stage(w, b.root)
            wait(lambda: w.catalog.root == b.root)
            close_settings(w)
            wait(lambda: second.id in w.play.actions)
            assert file_bytes(b.root) == b_tree
            assert not w.create.game and not w.create.history_popover.get_visible()
            print('PASS: shared settings, first save, staged files, polling, offline Play, covers, Files, history, edit and Trash.', flush=True)
            result = 0

        step = 'startup'

        def start():
            if not app.get_active_window():
                return True
            try:
                acceptance()
            except Exception:
                print(f'Failed shared library acceptance: {step}', flush=True)
                traceback.print_exc()
            finally:
                for w in app.get_windows():
                    if isinstance(w, Window) and not w.closing:
                        w.quit()
                app.quit()
            return False

        GLib.timeout_add(100, start)
        app.run(['kid-agent-shared-fixture'])
        return result


if __name__ == '__main__':
    raise SystemExit(run())
