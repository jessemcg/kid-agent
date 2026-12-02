from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from ..games.catalog import GameCatalog
from ..games.files import snapshot
from ..paths import APP_ID, RESOURCES
from ..player.launch import Player
from ..settings import Preferences
from .common import ask, background, button, info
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
.reference-pill > button { border-radius: 999px; padding: 3px 12px; min-height: 24px; font-size: .9em; }
.conversation-text, .conversation-text text { background-color: transparent; background-image: none; }
.conversation-photo { border-radius: 12px; }
button.picture-thumbnail { padding: 0; border: 0; border-radius: 12px; }
.picture-enlarge-badge { margin: 8px; padding: 5px; border-radius: 99px; color: white; background: rgba(0,0,0,.7); }
.picture-viewer { padding: 8px 16px 16px; }
.conversation-actions > flowboxchild:hover, .explore-choices > flowboxchild:hover {
  background-color: transparent; background-image: none; }
.explore-choices > flowboxchild { padding: 0; }
.question-pill {
  min-height: 32px; padding: 3px 14px; border-radius: 999px; font-weight: normal;
  color: @window_fg_color; background-image: none; border: none; box-shadow: none;
  background-color: mix(@window_bg_color, @kid_learn_blue, .22);
}
.question-pill:hover { background-color: mix(@window_bg_color, @kid_learn_blue, .32); }
.question-pill:active { background-color: mix(@window_bg_color, @kid_learn_blue, .42); }
.question-pill:disabled { opacity: .55; }
.question-pill:focus-visible { outline: 2px solid currentColor; outline-offset: -3px; }
.learn-tabs button { min-width: 0; font-weight: bold; border-radius: 8px; }
.learn-tabs button:not(:checked) label { opacity: .65; }
.learn-tabs button:checked { background-color: alpha(currentColor, .10); }
.learn-tabs button:checked:hover { background-color: alpha(currentColor, .15); }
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
        self.catalog = GameCatalog()
        self.player = None
        self.launching = False
        self.closing = False
        self.launch_generation = 0
        self.dialog_settings = None
        self.stack = Adw.ViewStack()
        self.learn = Learn(self)
        self.play = Play(self)
        self.create = Create(self)
        for name, title, illustration, obj in [('learn', 'Learn', 'system-help-symbolic', self.learn),
                                              ('play', 'Play', 'applications-games-symbolic', self.play),
                                              ('create', 'Create', 'document-edit-symbolic', self.create)]:
            self.stack.add_titled_with_icon(obj.widget, name, title, illustration)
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
        self.set_icon_name(APP_ID)

    def _layout(self, narrow, tight):
        current = self.get_current_breakpoint()
        self.learn.conversation.narrow(current in (narrow, tight))
        self.learn.conversation.set_compact(current is not None)
        self.create.conversation.narrow(current in (narrow, tight))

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
                        comments='Learn something. Play a game. Make one of your own.',
                        website='https://github.com/jessemcg/kid-agent', license_type=Gtk.License.GPL_3_0_ONLY).present(self)

    def installation(self, *_):
        info(self, 'Installation & updates', 'Offline starters are included. You do not need Pi to play them.\n\nStandalone installation: close Kid Agent before running kid-agent-update. Use kid-agent-update --rollback to return to the previous release.\n\nFor optional Pi, see the installation guide in the Kid Agent README. Wikipedia articles and pictures for Learn need no extra installation or key. Nothing is installed or updated on startup.')

    def play_game(self, game, focus):
        if self.player or self.launching:
            return
        self.launching = True
        focus.set_sensitive(False)
        def ready(value, error):
            self.launching = False
            focus.set_sensitive(True)
            if self.closing:
                return
            if error:
                info(self, 'This game is not ready', str(error))
            else:
                self.launch_player(value, game.title, focus)
        background(lambda: snapshot(game.files), ready)

    def launch_player(self, files, title, restore, callback=None):
        if self.player or self.launching or self.closing:
            return
        self.launching = True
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
            self.player = None
            self.launching = False
            self.stack.set_sensitive(True)
            self.stop_player.set_visible(False)
            self.present()
            if restore.get_root():
                restore.grab_focus()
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
        background(lambda: Player(files, title, finished), started)

    def stop_game(self, *_):
        if self.player:
            self.player.stop()
        elif self.launching:
            self.launch_generation += 1
            self.launching = False
            self.stop_player.set_visible(False)
            self.stack.set_sensitive(True)

    def close_requested(self, *_):
        if self.closing:
            return False
        conv = self.learn.conversation
        if self.create.unsaved() or conv.busy or conv.entry.get_text() or any(
                hint.busy or hint.entry.get_text() for hint in self.play.hints):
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
        self.learn.close()
        self.create.generation += 1
        self.create.conversation.close()
        self.play.close()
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
