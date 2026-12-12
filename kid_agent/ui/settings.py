from dataclasses import replace
from pathlib import Path

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from ..agent.openui import COMMAND as VISUAL_INSTALL, VERSION as VISUAL_VERSION, probe as visual_probe
from ..agent.pi import PiError, models
from ..games.catalog import GameCatalog
from ..learn.speech import VOICES
from ..maintenance import gui_update
from ..paths import RESOURCES
from ..settings import THINKING_LEVELS
from .common import ask, background, button, flow_add, section, text, vbox


class Settings:
    MODEL_FIELDS = {'tutor': 'Tutor model', 'planner': 'Game planner model', 'builder': 'Game builder model'}
    EFFORT_LABELS = ['Off', 'Minimal', 'Low', 'Medium', 'High', 'Extra high', 'Maximum']

    def __init__(self, window):
        self.window = window
        self.old = window.preferences
        self.folder = self.old.games_folder
        self.chooser = None
        self.saving = False
        self.models = {}
        self.updating = True
        self.closed = False
        self.dirty = False
        self.dialog = Adw.Dialog(title='Settings', content_height=650, content_width=645)
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        self.save_button = button('Save', self.save, suggest=True)
        bar.pack_end(self.save_button)
        toolbar.add_top_bar(bar)
        self.sections = self.boxed_list()
        general = self.general_section = Adw.ExpanderRow(title='General', subtitle='Child age, voice, desktop permission and games folder')
        self.model_section = Adw.ExpanderRow(title='Model settings', subtitle='Tutor, Game planner and Game builder')
        for row in (general, self.model_section):
            self.sections.append(row)
        skills = Adw.ActionRow(title='Agent Skills')
        opener = Gtk.Button(label='Open Folder', valign=Gtk.Align.CENTER)
        opener.connect('clicked', self._open_skills)
        opener.update_property([Gtk.AccessibleProperty.LABEL], ['Open Agent Skills Folder'])
        skills.add_suffix(opener)
        skills.set_activatable_widget(opener)
        self.sections.append(skills)
        self.update_pending = False
        self.update_row = Adw.ActionRow(title='App updates', subtitle='Check GitHub for a new version', use_markup=False)
        self.update_button = button('Update', self.update_app)
        self.update_button.add_css_class('flat')
        self.update_button.set_valign(Gtk.Align.CENTER)
        self.update_row.add_suffix(self.update_button)
        public_install = gui_update.apparent_install()
        if public_install and gui_update.standalone():
            self.update_row.set_activatable_widget(self.update_button)
        else:
            self.update_button.set_sensitive(False)
            self.update_row.set_subtitle(
                'Updates unavailable: Kid Agent couldn’t verify this installation.' if public_install else
                'In-app updates require the GitHub installer.'
            )
        self.sections.append(self.update_row)
        toolbar.set_content(section(self.sections))
        self.feedback = text('', 'caption')
        self.feedback.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.feedback.set_max_width_chars(55)
        self.feedback.set_margin_top(10)
        self.feedback.set_margin_bottom(10)
        self.feedback.set_margin_start(18)
        self.feedback.set_margin_end(18)
        toolbar.add_bottom_bar(self.feedback)
        self.dialog.set_child(toolbar)
        self.dialog.connect('close-attempt', self.dirty_close)
        self.dialog.connect('closed', self.close)
        self.checks = {}
        self.efforts = {}
        self.model_ids = {}

        age = Adw.ActionRow(title='Child age', subtitle='Used to choose words and examples · 8 to 12')
        general.add_row(age)
        self.age = Gtk.SpinButton.new_with_range(8, 12, 1)
        self.age.set_value(self.old.age)
        self.age.connect('value-changed', self.changed)
        self.age.set_valign(Gtk.Align.CENTER)
        age.add_suffix(self.age)
        age.set_activatable_widget(self.age)

        voice_row = Adw.ActionRow(title='Read-aloud voice')
        self.voice = Gtk.DropDown.new_from_strings(['Zoey (female)', 'Easton (male)'])
        self.voice.set_valign(Gtk.Align.CENTER)
        self.voice.update_property([Gtk.AccessibleProperty.LABEL], ['Read-aloud voice'])
        self.voice.set_selected(VOICES.index(self.old.learn_voice))
        self.voice.connect('notify::selected', self.changed)
        voice_row.add_suffix(self.voice)
        voice_row.set_activatable_widget(self.voice)
        general.add_row(voice_row)

        self.remember_desktop = Adw.SwitchRow(title='Remember desktop permission for Create',
                                              subtitle='Ask GNOME to remember a permission you grant. Off by default.',
                                              active=self.old.remember_create_desktop)
        self.remember_desktop.connect('notify::active', self.changed)
        general.add_row(self.remember_desktop)

        folder_contents = vbox(6)
        for side in ('top', 'bottom', 'start', 'end'):
            folder_contents.set_property(f'margin-{side}', 12)
        folder_row = Gtk.ListBoxRow(child=folder_contents, activatable=False, selectable=False, focusable=False)
        general.add_row(folder_row)
        folder_title = text('Games folder', 'heading')
        folder_title.set_accessible_role(Gtk.AccessibleRole.HEADING)
        folder_contents.append(folder_title)
        self.folder_label = text('', 'dim-label')
        self.folder_label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.folder_label.set_selectable(True)
        folder_contents.append(self.folder_label)
        controls = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, min_children_per_line=1,
                               max_children_per_line=2, column_spacing=5, halign=Gtk.Align.START)
        self.choose_button = button('Choose folder…', self.choose_folder)
        self.default_button = button('Use default', lambda _: self.stage_folder(''))
        for control in (self.choose_button, self.default_button):
            flow_add(controls, control)
        folder_contents.append(controls)
        folder_contents.append(text('Games already on this computer stay in their current folder.', 'dim-label'))
        self.show_folder()

        for field, title in self.MODEL_FIELDS.items():
            contents = vbox(6)
            for side in ('top', 'bottom', 'start', 'end'):
                contents.set_property(f'margin-{side}', 12)
            rows = self.boxed_list()
            contents.append(rows)
            self.model_section.add_row(Gtk.ListBoxRow(child=contents, activatable=False, selectable=False, focusable=False))
            drop = Gtk.DropDown(enable_search=True)
            drop.update_property([Gtk.AccessibleProperty.LABEL], [title])
            row = self.model_row(rows, title, drop, heading=True)
            effort = Gtk.DropDown.new_from_strings(self.EFFORT_LABELS)
            effort.update_property([Gtk.AccessibleProperty.LABEL], [f'{title} reasoning effort'])
            effort.set_selected(THINKING_LEVELS.index(getattr(self.old, f'{field}_thinking')))
            effort_row = self.model_row(rows, 'Reasoning effort', effort)
            self.checks[field] = (row, drop)
            self.efforts[field] = (effort_row, effort)
            drop.connect('notify::selected', self.changed_model, field)
            effort.connect('notify::selected', self.changed)

        visual = Adw.ActionRow(title='Visual answers', subtitle='Checking the optional Pi extension…', use_markup=False)
        self.model_section.add_row(visual)

        def visual_status(result, error):
            if self.closed:
                return
            if not error and result.ready:
                content = f'Available · pi-openui {VISUAL_VERSION}'
            else:
                state = result.state if result else ''
                content = {'no-pi': 'Install Pi first.', 'old-pi': 'Requires Pi 1.9.1 or newer.',
                           'no-node': 'Requires Node.js 22.18 or newer.',
                           'viewer-failed': 'The local viewer could not draw its test visual.',
                           'incompatible': 'Incompatible pi-openui. Review your existing Pi package before changing it.'
                           }.get(state, 'Optional extension not installed.')
                if state == 'absent':
                    content += f'\nParent setup: {VISUAL_INSTALL}'
            visual.set_subtitle(content)

        background(visual_probe, visual_status)
        self.fill_models({}, None, loading=True)
        self.changed()
        background(models, self.fill_models)

    @staticmethod
    def boxed_list():
        return Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, valign=Gtk.Align.START, css_classes=['boxed-list'])

    @staticmethod
    def model_row(parent, title, widget, *, heading=False):
        row = Gtk.ListBoxRow(activatable=False, selectable=False, focusable=False)
        contents = vbox(4)
        for side in ('top', 'bottom', 'start', 'end'):
            contents.set_property(f'margin-{side}', 10)
        label = text(title, 'heading' if heading else None)
        if heading:
            label.set_accessible_role(Gtk.AccessibleRole.HEADING)
        contents.append(label)
        contents.append(widget)
        hint = text('', 'dim-label')
        hint.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        contents.append(hint)
        row.set_child(contents)
        parent.append(row)
        return hint

    def fill_models(self, available, error, loading=False):
        if self.closed:
            return
        self.updating = True
        self.models = available or {}
        for field, (_, combo) in self.checks.items():
            prior = self.model_choice(field) if field in self.model_ids else getattr(self.old, field)
            ids = ['', *self.models]
            labels = ['Not selected', *self.models]
            if prior and prior not in ids:
                ids.append(prior)
                labels.append(f'{prior} · {"Saved" if loading else "Unavailable"}')
            self.model_ids[field] = ids
            combo.set_model(Gtk.StringList.new(labels))
            combo.set_selected(ids.index(prior))
            combo.set_sensitive(not loading and len(ids) > 1)
            self.describe_model(field, loading=loading, error=error)
        self.updating = False

    def describe_model(self, field, *, loading=False, error=None):
        choice = self.model_choice(field)
        hint, _ = self.checks[field]
        effort_hint, effort = self.efforts[field]
        supported = self.models.get(choice, False)
        effort.set_sensitive(supported)
        if supported:
            effort_note = 'Pi may adjust this level to one the model supports.'
        elif choice and choice not in self.models:
            effort_note = 'Saved effort is preserved while this model is unavailable.'
        elif choice:
            effort_note = 'This model does not offer adjustable reasoning.'
        else:
            effort_note = ''
        effort_hint.set_label(effort_note)
        effort_hint.set_visible(bool(effort_note))
        if loading:
            note = 'Loading available models…'
        elif choice and choice not in self.models:
            note = 'Saved model unavailable.'
        elif not self.models:
            note = str(error) if isinstance(error, PiError) else 'No available models. Check your Pi installation and login.'
        else:
            note = ''
        hint.set_label(note)
        hint.set_visible(bool(note))

    def model_choice(self, field):
        index = self.checks[field][1].get_selected()
        choices = self.model_ids.get(field, ())
        return choices[index] if index < len(choices) else ''

    def changed_model(self, _combo, _prop, field):
        if self.updating:
            return
        self.updating = True
        self.efforts[field][1].set_selected(0)
        self.describe_model(field)
        self.updating = False
        self.changed()

    def value(self):
        selections = {f: self.model_choice(f) for f in self.MODEL_FIELDS}
        efforts = {f'{f}_thinking': THINKING_LEVELS[effort.get_selected()] for f, (_, effort) in self.efforts.items()}
        return replace(self.old, age=self.age.get_value_as_int(), learn_voice=VOICES[self.voice.get_selected()],
                       remember_create_desktop=self.remember_desktop.get_active(), **selections, **efforts)

    def show_folder(self):
        default = str(GameCatalog().root)
        label = f'Current folder: {self.old.games_folder or default}'
        if self.folder != self.old.games_folder:
            label += f'\nAfter Save: {self.folder or default}'
        self.folder_label.set_label(label)
        self.default_button.set_sensitive(bool(self.folder) and not self.saving)

    def stage_folder(self, folder):
        if not self.saving and not self.closed:
            self.folder = '' if folder == str(GameCatalog().root) else folder
            self.show_folder()
            self.changed()

    def choose_folder(self, *_):
        if self.chooser or self.saving or self.closed:
            return
        chooser = self.chooser = Gtk.FileChooserNative.new('Choose Games folder', self.window,
                                                          Gtk.FileChooserAction.SELECT_FOLDER, 'Choose folder', 'Cancel')
        chooser.set_modal(True)
        chooser.set_create_folders(True)
        path = Path(self.folder) if self.folder else GameCatalog().root
        if path.is_dir():
            chooser.set_current_folder(Gio.File.new_for_path(str(path)))

        def response(_, result):
            if self.chooser is not chooser:
                return
            self.chooser = None
            file = chooser.get_file() if result == Gtk.ResponseType.ACCEPT else None
            chooser.destroy()
            if file:
                path = file.get_path()
                if path:
                    self.stage_folder(path)
                else:
                    self.show_feedback('Choose a folder accessible through the filesystem.')

        chooser.connect('response', response)
        chooser.show()

    def close(self, *_):
        self.closed = True
        if self.chooser:
            chooser, self.chooser = self.chooser, None
            chooser.destroy()

    def _open_skills(self, _button):
        folder = RESOURCES / 'skills'
        if not folder.is_dir():
            self.show_feedback(f'Agent Skills folder not found: {folder}')
            return

        def finished(_source, result):
            try:
                Gio.AppInfo.launch_default_for_uri_finish(result)
            except GLib.Error as exc:
                self.show_feedback(f'Unable to open Agent Skills: {exc.message}')

        try:
            Gio.AppInfo.launch_default_for_uri_async(folder.as_uri(), None, None, finished)
        except GLib.Error as exc:
            self.show_feedback(f'Unable to open Agent Skills: {exc.message}')

    def show_feedback(self, message):
        self.feedback.set_label(message)
        self.feedback.set_visible(bool(message))

    def changed(self, *_):
        if self.updating:
            return
        message = ''
        try:
            self.dirty = self.value() != self.old or self.folder != self.old.games_folder
        except ValueError as exc:
            self.dirty = True
            message = str(exc)
        self.save_button.set_sensitive(self.dirty and not self.window.settings_error and not self.saving)
        self.choose_button.set_sensitive(not self.saving)
        self.default_button.set_sensitive(bool(self.folder) and not self.saving)
        self.dialog.set_can_close(not self.dirty)
        self.show_feedback(self.window.settings_error + ' The file was not changed.' if self.window.settings_error else message)

    def dirty_close(self, *_):
        ask(self.window, 'Discard unsaved settings?', 'Your saved settings will stay as they were.', 'Discard changes', self.dialog.force_close)

    def update_app(self, *_):
        if self.update_pending or self.closed or self.window.closing or not self.update_button.get_sensitive():
            return
        self.update_pending = True
        self.update_button.set_sensitive(False)
        self.update_row.set_subtitle('Checking…')

        def finish(message):
            if not self.closed and not self.window.closing:
                self.update_row.set_subtitle(message)
                self.update_button.set_sensitive(True)
                self.update_pending = False

        def ready():
            w = self.window
            if self.closed or w.closing:
                return False
            if self.dirty or self.saving or self.chooser:
                finish('Save or discard your settings before updating.')
                return False
            conv = w.learn.conversation
            if (w.game_operations or w.launching or w.player or w.create.unsaved() or w.create.staging
                    or w.create.publishing or w.create.restore_confirmation or conv.busy or conv.entry.get_text()):
                finish('Finish your current work and close any game or preview before updating.')
                return False
            return True

        def confirmed():
            if ready():
                try:
                    gui_update.start()
                except (OSError, ValueError) as exc:
                    finish(f'Could not start the updater: {exc}')
                else:
                    self.dialog.force_close()
                    self.window.quit()

        def checked(available, error):
            if self.closed or self.window.closing:
                return
            if error:
                finish(str(error))
            elif not available:
                finish('You’re up to date.')
            elif ready():
                self.update_row.set_subtitle('An update is available.')
                ask(self.window, 'Update Kid Agent?', 'Kid Agent will close, install the latest official version, '
                    'and reopen. Your settings and saved games stay as they are.', 'Update and restart', confirmed,
                    cancel_label='Not now', cancelled=lambda: finish('Update cancelled.'), destructive=False)

        background(gui_update.check, checked)

    def save(self, *_):
        if self.window.settings_error or not self.dirty or self.saving or self.chooser:
            return
        folder = self.folder
        if not folder or folder == self.old.games_folder:
            self.commit(folder)
            return
        try:
            self.window.check_switch()
        except ValueError as exc:
            self.show_feedback(f'Not saved: {exc}')
            return
        self.saving = True
        self.changed()
        self.show_feedback('Checking Games folder…')

        def checked(choice, error):
            if self.closed or self.window.closing:
                return
            if error:
                self.cancel_save()
                self.show_feedback(f'Not saved: {error}')
                return
            if not choice.setup:
                self.commit(str(choice.root), choice)
                return
            new = choice.setup == 'new'
            body = ('Expecting someone else’s games? Wait for the shared folder to finish syncing instead.' if new else
                    'Use the existing games and their history in place? This adds a library identity without rewriting the games.')
            ask(self.window, 'Start a shared library?' if new else 'Use this Kid Agent library?',
                body + '\n\nGames already on this computer stay in their current folder.',
                'Start library' if new else 'Use library', lambda: self.commit(str(choice.root), choice),
                destructive=False, cancelled=self.cancel_save)

        background(lambda: GameCatalog.inspect(folder), checked)

    def cancel_save(self):
        self.saving = False
        self.changed()

    def commit(self, folder, choice=None):
        if self.closed or self.window.closing:
            return
        self.saving = False
        try:
            self.old = self.window.save_preferences(self.value(), folder, choice)
            self.folder = self.old.games_folder
        except (OSError, ValueError, TypeError) as exc:
            self.changed()
            self.show_feedback(f'Not saved: {exc}')
            return
        self.show_folder()
        self.changed()
        self.show_feedback('Saved. New sessions will use these settings.')
