from gi.repository import Adw, Gtk

from ..agent.pi import PiError, models
from ..learn.speech import VOICES
from ..settings import Preferences, THINKING_LEVELS
from .common import ask, background, button, section, text, vbox


class Settings:
    MODEL_FIELDS = {'tutor': 'Tutor model', 'planner': 'Game planner model', 'builder': 'Game builder model'}
    EFFORT_LABELS = ['Off', 'Minimal', 'Low', 'Medium', 'High', 'Extra high', 'Maximum']

    def __init__(self, window):
        self.window = window
        self.old = window.preferences
        self.models = {}
        self.updating = True
        self.closed = False
        self.dirty = False
        self.dialog = Adw.Dialog(title='Parent settings', content_height=650, content_width=645)
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        self.save_button = button('Save', self.save, suggest=True)
        bar.pack_end(self.save_button)
        toolbar.add_top_bar(bar)
        column = vbox(12)
        general = Adw.PreferencesGroup(title='General')
        column.append(general)
        models_group = Adw.PreferencesGroup()
        column.append(models_group)
        self.model_section = Adw.ExpanderRow(title='Model settings', subtitle='Tutor, Game planner and Game builder')
        models_group.add(self.model_section)
        toolbar.set_content(section(column))
        self.feedback = text('', 'caption')
        self.feedback.set_margin_top(10)
        self.feedback.set_margin_bottom(10)
        self.feedback.set_margin_start(18)
        self.feedback.set_margin_end(18)
        toolbar.add_bottom_bar(self.feedback)
        self.dialog.set_child(toolbar)
        self.dialog.connect('close-attempt', self.dirty_close)
        self.dialog.connect('closed', lambda *_: setattr(self, 'closed', True))
        self.checks = {}
        self.efforts = {}
        self.model_ids = {}

        age = Adw.ActionRow(title='Child age', subtitle='Used to choose words and examples · 8 to 12')
        general.add(age)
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
        general.add(voice_row)

        for field, title in self.MODEL_FIELDS.items():
            drop = Gtk.DropDown(enable_search=True, hexpand=True)
            drop.set_size_request(190, -1)
            row = self.row(self.model_section, title, drop)
            effort = Gtk.DropDown.new_from_strings(self.EFFORT_LABELS)
            effort.set_selected(THINKING_LEVELS.index(getattr(self.old, f'{field}_thinking')))
            effort_row = self.row(self.model_section, 'Reasoning effort', effort)
            self.checks[field] = (row, drop)
            self.efforts[field] = (effort_row, effort)
            drop.connect('notify::selected', self.changed_model, field)
            effort.connect('notify::selected', self.changed)

        self.catalog_status = Adw.ActionRow(title='Pi models')
        self.model_section.add_row(self.catalog_status)

        self.fill_models({}, None, loading=True)
        self.changed()
        background(models, self.fill_models)

    @staticmethod
    def row(parent, title, widget):
        row = Adw.ActionRow(title=title)
        widget.set_valign(Gtk.Align.CENTER)
        row.add_suffix(widget)
        parent.add_row(row)
        return row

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
            self.describe_model(field, loading=loading)
        self.updating = False
        if loading:
            status = 'Loading available Pi models…'
        elif error:
            status = str(error) if isinstance(error, PiError) else 'Could not load Pi models. Check the local Pi installation and login.'
        elif not self.models:
            status = 'No authenticated models found. Sign in to Pi, then reopen Parent settings.'
        else:
            status = 'Changes apply to new sessions.'
        self.catalog_status.set_subtitle(status)

    def describe_model(self, field, *, loading=False):
        choice = self.model_choice(field)
        row, _ = self.checks[field]
        effort_row, effort = self.efforts[field]
        supported = self.models.get(choice, False)
        effort.set_sensitive(supported)
        if supported:
            effort_row.set_subtitle('Pi may adjust the requested level to one this model supports.')
        elif choice and choice not in self.models:
            effort_row.set_subtitle('Saved effort is preserved while this model is unavailable.')
        elif choice:
            effort_row.set_subtitle('This model does not advertise adjustable reasoning.')
            # Keep the stored value if a provider changes its catalog; Pi will turn it off at launch.
        else:
            effort_row.set_subtitle('Choose a reasoning model to change this setting.')
        if loading:
            subtitle = 'Loading available Pi models…'
        elif choice:
            subtitle = choice if choice in self.models else f'{choice} · Unavailable'
        else:
            subtitle = 'Choose an authenticated model' if self.models else 'No available Pi models'
        row.set_subtitle(subtitle)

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
        return Preferences(age=self.age.get_value_as_int(), learn_voice=VOICES[self.voice.get_selected()],
                           **selections, **efforts)

    def show_feedback(self, message):
        self.feedback.set_label(message)
        self.feedback.set_visible(bool(message))

    def changed(self, *_):
        if self.updating:
            return
        message = ''
        try:
            self.dirty = self.value() != self.old
        except ValueError as exc:
            self.dirty = True
            message = str(exc)
        self.save_button.set_sensitive(self.dirty and not self.window.settings_error)
        self.dialog.set_can_close(not self.dirty)
        self.show_feedback(self.window.settings_error + ' The file was not changed.' if self.window.settings_error else message)

    def dirty_close(self, *_):
        ask(self.window, 'Discard unsaved settings?', 'Your saved settings will stay as they were.', 'Discard changes', self.dialog.force_close)

    def save(self, *_):
        if self.window.settings_error or not self.dirty:
            return
        try:
            value = self.value()
            value.save()
        except (OSError, ValueError) as exc:
            self.show_feedback(f'Not saved: {exc}')
            return
        self.old = value
        self.window.set_preferences(value)
        self.changed()
        self.show_feedback('Saved. New sessions will use these settings.')
