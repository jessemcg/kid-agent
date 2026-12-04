from dataclasses import replace
import os
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..games.catalog import GameCatalog, private_folder
from ..games.files import snapshot
from ..paths import APP_ID, RESOURCES
from ..player.launch import Player
from ..settings import Preferences
from .common import ask, background, button, info, trash_folder
from .create import Create
from .learn import Learn
from .play import Play
from .settings import Settings

CSS = b'''
.game-card { padding: 13px; border-radius: 13px; background-color: @card_bg_color; color: @card_fg_color;
  border: 1px solid alpha(currentColor, .20); }
@define-color kid_reader_bg mix(@window_bg_color, @window_fg_color, .08);
@define-color kid_learn_blue #3584e4;
.conversation-card { padding: 10px; border-radius: 12px; background-color: @kid_reader_bg; color: @window_fg_color; }
.conversation-text { font-size: 1.25em; }
button.reference-pill, .reference-pill > button { border-radius: 999px; padding: 3px 12px; min-height: 24px; font-size: .9em; }
.conversation-text, .conversation-text text { background-color: transparent; background-image: none; }
.conversation-photo { border-radius: 12px; }
button.picture-thumbnail { padding: 0; border: 0; border-radius: 12px; }
.picture-enlarge-badge { margin: 8px; padding: 5px; border-radius: 99px; color: white; background: rgba(0,0,0,.7); }
.picture-viewer { padding: 8px 16px 16px; }
flowboxchild.action-wrapper:hover { background-color: transparent; background-image: none; }
.game-cover { border-radius: 7px; background-color: alpha(currentColor, .08); }
.question-choices > flowboxchild, .create-actions > flowboxchild { padding: 0; }
.question-pill {
  min-height: 32px; padding: 3px 14px; border-radius: 999px; font-weight: normal;
  color: @window_fg_color; background-image: none; border: none; box-shadow: none;
  background-color: mix(@window_bg_color, @kid_learn_blue, .22);
}
.question-pill:hover { background-color: mix(@window_bg_color, @kid_learn_blue, .32); }
.question-pill:active { background-color: mix(@window_bg_color, @kid_learn_blue, .42); }
.question-pill:disabled { opacity: .55; }
.question-pill:focus-visible, flowboxchild.action-wrapper button:focus-visible {
  outline: 2px solid currentColor; outline-offset: -3px;
}
.conversation-tabs button { min-width: 0; font-weight: bold; border-radius: 8px; }
.conversation-tabs button:not(:checked) label { opacity: .65; }
.conversation-tabs button:checked { background-color: alpha(currentColor, .10); }
.conversation-tabs button:checked:hover { background-color: alpha(currentColor, .15); }
.view-title { padding-bottom: 5px; border-bottom: 3px solid; }
.learn-title { border-bottom-color: @kid_learn_blue; }
.play-title { border-bottom-color: #2b966b; }
.create-title { border-bottom-color: #a566c5; }
'''


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Kid Agent', default_width=875, default_height=690)
        self.set_size_request(320, 405)
        self.settings_error = ''
        try:
            self.preferences = Preferences.load()
        except (ValueError, OSError, TypeError) as exc:
            self.preferences = Preferences()
            self.settings_error = f'Could not read preferences: {exc}'
        self.catalog = GameCatalog(self.preferences.games_folder or None, identity=self.preferences.games_identity)
        self.library_generation = 0
        self.player = None
        self.game_operations = set()
        self.launching = self.stop_launching = False
        self.closing = False
        self.launch_generation = 0
        self.dialog_settings = None
        self.stack = Adw.ViewStack()
        self.learn = Learn(self)
        self.play = Play(self)
        self.create = Create(self)
        for name, title, illustration, obj in [('learn', 'Learn', 'system-help-symbolic', self.learn),
                                              ('create', 'Create', 'document-edit-symbolic', self.create),
                                              ('play', 'Play', 'applications-games-symbolic', self.play)]:
            self.stack.add_titled_with_icon(obj.widget, name, title, illustration)
        self.stack.connect('notify::visible-child-name', self._view_changed)
        main = Adw.ToolbarView()
        header = Adw.HeaderBar()
        title = Adw.WindowTitle(title='Kid Agent')
        title.set_visible(False)
        switch = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        title_stack = Gtk.Box()
        title_stack.append(title)
        title_stack.append(switch)
        header.set_title_widget(title_stack)
        bar = Adw.ViewSwitcherBar(stack=self.stack, reveal=False)
        main.add_bottom_bar(bar)
        self.stop_player = button('Stop game', self.stop_game)
        self.stop_player.set_visible(False)
        header.pack_start(self.stop_player)
        menu = Gio.Menu()
        for label, action in [('Parent settings', 'settings'), ('About Kid Agent', 'about'), ('Installation & updates', 'installation')]:
            menu.append(label, f'win.{action}')
        menu_button = Gtk.MenuButton(icon_name='open-menu-symbolic', menu_model=menu, tooltip_text='Menu')
        header.pack_end(menu_button)
        main.add_top_bar(header)
        main.set_content(self.stack)
        self.set_content(main)
        short = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-height: 540sp'))
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 630sp'))
        tight = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 360sp'))
        for bp in (narrow, tight):
            bp.add_setter(switch, 'visible', False)
            bp.add_setter(title, 'visible', True)
            bp.add_setter(bar, 'reveal', True)
        tight.add_setter(self.learn.conversation.tab_row, 'orientation', Gtk.Orientation.VERTICAL)
        tight.add_setter(self.learn.conversation.reset_button, 'halign', Gtk.Align.END)
        self.connect('notify::current-breakpoint', lambda *_: self._layout(narrow, tight))
        self.add_breakpoint(short)
        self.add_breakpoint(narrow)  # takes precedence when both conditions match
        self.add_breakpoint(tight)
        self._layout(narrow, tight)
        for name, callback in [('settings', self.settings), ('about', self.about), ('installation', self.installation)]:
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', callback)
            self.add_action(action)
        self.connect('close-request', self.close_requested)
        self.connect('notify::is-active', self._active_changed)
        self.set_icon_name(APP_ID)

    def _layout(self, narrow, tight):
        current = self.get_current_breakpoint()
        self.learn.conversation.narrow(current in (narrow, tight))
        self.learn.conversation.set_compact(current is not None)
        self.create.layout(narrow=current in (narrow, tight), compact=current is not None)

    def _view_changed(self, *_):
        view = self.stack.get_visible_child_name()
        if view != 'learn':
            self.learn.leave()

    def _active_changed(self, *_):
        if self.is_active() and self.play.widget.get_mapped():
            self.play.refresh()

    def current_library(self, catalog, generation):
        return not self.closing and self.catalog is catalog and self.library_generation == generation

    def check_switch(self):
        if self.closing or self.player or self.launching:
            raise ValueError('Close the game or preview before changing Games folder.')
        if self.game_operations or self.create.publishing or self.create.staging or self.create.restore_confirmation:
            raise ValueError('Finish or close the current game operation before changing Games folder.')
        if self.create.unsaved():
            raise ValueError('Finish or save your work in Create, or choose Start over there, before changing Games folder.')

    @staticmethod
    def inspect_games_folder(folder, current):
        root = Path(folder)
        default = GameCatalog().root
        for other in {default, current.root}:
            if root.is_relative_to(other) or other.is_relative_to(root):
                raise ValueError('Choose a separate folder, not a folder inside or containing a game library.')
        return GameCatalog.inspect(root)

    def save_preferences(self, value, folder, choice=None):
        """The only catalog handoff: persist first, then invalidate the old UI."""
        if self.settings_error:
            raise ValueError(self.settings_error)
        if folder == self.preferences.games_folder:
            value.save()
            self.set_preferences(value)
            return value
        self.check_switch()
        if folder:
            if not choice or str(choice.root) != folder:
                raise ValueError('Choose and validate a Games folder first.')
            # A newer settings schema must not be overwritten or initialize a library.
            Preferences.load()
            catalog = choice.open()
        else:
            catalog = GameCatalog()
            if catalog.root != catalog.root.resolve():
                raise ValueError(f'The default Games folder uses a linked path: {catalog.root}')
            if os.path.lexists(catalog.root):
                private_folder(catalog.root)
        value = replace(value, games_folder=folder, games_identity=catalog.identity)
        value.save()
        self.library_generation += 1
        self.catalog = catalog
        self.create.switch_catalog(catalog)
        self.play.switched()
        self.set_preferences(value)
        return value

    def set_preferences(self, value):
        old = self.preferences
        self.preferences = value
        self.learn.preferences_changed(old)

    def settings(self, *_):
        if not self.dialog_settings or self.dialog_settings.closed:
            self.dialog_settings = Settings(self)
        self.dialog_settings.dialog.present(self)

    def about(self, *_):
        Adw.AboutDialog(application_name='Kid Agent', application_icon=APP_ID, version='0.1.0',
                        comments='Learn something. Make a game. Play what you made.',
                        website='https://github.com/jessemcg/kid-agent', license_type=Gtk.License.GPL_3_0_ONLY).present(self)

    def installation(self, *_):
        info(self, 'Installation & updates', 'Snake is included as an editable example. You do not need Pi to play saved games.\n\nStandalone installation: close Kid Agent before running kid-agent-update. Use kid-agent-update --rollback to return to the previous release.\n\nFor optional Pi, see the installation guide in the Kid Agent README. Wikipedia articles and pictures for Learn need no extra installation or key. Nothing is installed or updated on startup.')

    def game_busy(self, key):
        return key in self.game_operations

    def begin_game(self, key):
        if self.closing or self.game_busy(key):
            return False
        self.game_operations.add(key)
        return True

    def end_game(self, key):
        self.game_operations.discard(key)

    def delete_game(self, game, focus):
        catalog, generation = self.catalog, self.library_generation
        if game.library != catalog.scope:
            return
        editing = self.create.game and self.create.game.id == game.id
        if (self.launching or self.player or (editing and self.create.opening)
                or (self.create.staging and not self.create.game) or not self.begin_game(game.id)):
            info(self, 'This game is busy', 'Try deleting it again when it is ready.')
            return
        body = 'All saved versions of this game will move to the Trash together.'
        if catalog.shared:
            body += '\n\nDeleting this game also removes it from the shared folder on other computers.'
        if not game.kept or (editing and self.create.unsaved()):
            body += ' The unfinished idea for this game will also be removed from Kid Agent.'
        focus.grab_focus()

        def finished(_, error):
            if not self.current_library(catalog, generation):
                return
            self.end_game(game.id)
            focus.set_sensitive(True)
            if error:
                if focus.get_mapped():
                    focus.grab_focus()
                info(self, 'Could not move the game to Trash', str(error))
                return
            self.create.deleted(game)
            if self.play.generation:
                self.play.refresh(deleted=game.id)

        def remove():
            if self.current_library(catalog, generation):
                focus.set_sensitive(False)
                background(lambda: catalog.delete(game.id, game.revision, trash_folder), finished)

        def cancel():
            if self.current_library(catalog, generation):
                self.end_game(game.id)

        ask(self, f'Delete “{game.title}”?', body, 'Move to Trash', remove,
            cancel_label='Keep game', cancelled=cancel)

    def play_game(self, game, focus):
        catalog, generation = self.catalog, self.library_generation
        if game.library != catalog.scope or self.player or self.launching or not self.begin_game(game.id):
            return
        self.launching = True
        focus.set_sensitive(False)

        def load():
            with catalog.access(game.id, game.revision) as current:
                if not current.kept:
                    raise ValueError('Save the game in Create before playing it here.')
                return snapshot(current.files)

        def release():
            self.end_game(game.id)
            if not focus.get_root() and self.play.widget.get_mapped():
                replacement = self.play.actions.get(game.id) or next(iter(self.play.actions.values()), None)
                if replacement and replacement.get_mapped():
                    replacement.grab_focus()

        def ready(value, error):
            if not self.current_library(catalog, generation):
                return
            self.launching = False
            focus.set_sensitive(True)
            if self.closing or error:
                self.end_game(game.id)
                if not self.closing:
                    info(self, 'This game is not ready', str(error))
            elif not self.launch_player(value, game.title, focus, release=release):
                self.end_game(game.id)

        background(load, ready)

    def launch_player(self, files, title, restore, callback=None, *, release=None):
        if self.player or self.launching or self.closing:
            return False

        self.launching = True
        self.stop_launching = False
        self.launch_generation += 1
        generation = self.launch_generation
        self.stop_player.set_visible(True)
        self.stop_player.set_label('Stop game')
        self.stack.set_sensitive(False)
        def finished(code):
            GLib.idle_add(ended, code)
        def ended(code):
            if generation != self.launch_generation or self.closing:
                return False
            if self.stop_launching:
                code = -99
            self.player = None
            self.launching = self.stop_launching = False
            self.stack.set_sensitive(True)
            self.stop_player.set_visible(False)
            self.stop_player.set_sensitive(True)
            self.present()
            if restore.get_root():
                restore.grab_focus()
            if release:
                release()
            if callback:
                callback(code)
            if code > 0 and not callback:
                info(self, 'This game could not open', 'The isolated player needs GTK, WebKitGTK and Linux network isolation. No fallback browser was opened.')
            elif code < 0 and not callback and code != -99:
                info(self, 'This game stopped', 'Kid Agent is still ready to play another game.')
            return False
        def started(player, error):
            if generation != self.launch_generation or self.closing:
                if player:
                    player.stop()
                return
            # A very fast exit may already have run its callback.
            if not self.launching:
                return
            self.launching = False
            if error:
                ended(2)
            else:
                self.player = player
                if self.stop_launching:
                    player.stop()
        background(lambda: Player(files, title, finished), started)
        return True

    def stop_game(self, *_):
        if self.player:
            self.player.stop()
        elif self.launching and self.stop_player.get_visible():
            # Keep the gate until the requested stop's helper has been reaped.
            self.stop_launching = True
            self.stop_player.set_sensitive(False)
            self.stop_player.set_label('Stopping…')

    def close_requested(self, *_):
        if self.closing:
            return False
        if self.create.publishing:
            return True  # Let the explicitly requested atomic Save settle before closing.
        conv = self.learn.conversation
        if self.create.unsaved() or conv.busy or conv.entry.get_text():
            ask(self, 'Close Kid Agent?', 'Unfinished conversations and previews will be cleared. Kept games stay safe.',
                'Close Kid Agent', self.quit)
            return True
        self._cleanup()
        return False

    def quit(self):
        self._cleanup()
        self.close()

    def _cleanup(self):
        self.closing = True
        self.launch_generation += 1
        self.play.stop_poll()
        self.learn.close()
        self.create.generation += 1
        self.create.conversation.close()
        self.create.release_build()
        if self.player:
            self.player.stop()


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        self.connect('activate', self.activate_window)

    def activate_window(self, *_):
        if not self.get_active_window():
            css = Gtk.CssProvider()
            css.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            Gtk.IconTheme.get_for_display(Gdk.Display.get_default()).add_search_path(str(RESOURCES / 'icons'))
            Window(self).present()
        else:
            self.get_active_window().present()
