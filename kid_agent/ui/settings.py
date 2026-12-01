from gi.repository import Adw, Gtk

from ..agent.pi import models
from ..settings import Preferences
from .common import ask, background, button, section, text, vbox


class Settings:
    MODEL_FIELDS = {'tutor': 'Tutor model', 'planner': 'Game planner model', 'builder': 'Game builder model'}

    def __init__(self, window):
        self.window = window
        self.old = window.preferences
        self.models = []
        self.updating = False
        self.closed = False
        self.dirty = False
        self.dialog = Adw.Dialog(title='Parent settings', content_height=650, content_width=645)
        toolbar = Adw.ToolbarView()
        bar = Adw.HeaderBar()
        self.save_button = button('Save', self.save, suggest=True)
        bar.pack_end(self.save_button)
        toolbar.add_top_bar(bar)
        column = vbox(12)
        column.append(text('Kid Agent does not ask for a name or birth date. Changes apply to new sessions.'))
        settings = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        settings.add_css_class('boxed-list')
        column.append(settings)
        self.feedback = text('', 'caption')
        column.append(self.feedback)
        toolbar.set_content(section(column))
        self.dialog.set_child(toolbar)
        self.dialog.connect('close-attempt', self.dirty_close)
        self.dialog.connect('closed', lambda *_: setattr(self, 'closed', True))
        self.checks = {}

        age = Adw.ExpanderRow(title='Child age', subtitle='Used to choose words and examples · 8 to 12')
        settings.append(age)
        self.age = Gtk.SpinButton.new_with_range(8, 12, 1)
        self.age.set_value(self.old.age)
        self.age.connect('value-changed', self.changed)
        self.row(age, 'Age in years', self.age)

        online = Adw.ExpanderRow(title='Online features', subtitle='Off by default · Play works without an account')
        settings.append(online)
        online.add_row(Adw.ActionRow(title='Before turning on online features',
            subtitle='The selected chat services receive the questions, age guidance, and relevant game content. They may retain data or charge the account. Conversations are temporary here; kept games and settings stay on this computer.', subtitle_lines=0))
        online.add_row(Adw.ActionRow(title='Verify eligibility with each provider',
            subtitle='An adult account or a checkbox does not grant permission for child use. Leave online features off if any terms are unclear. Never send identifying details.', subtitle_lines=0))
        self.online = self.switch(online, 'Allow selected model services', self.old.online)
        self.eligible = self.switch(online, 'I verified these specific model accounts and terms for this use', bool(self.old.eligible_models))
        online.add_row(Adw.ActionRow(title='Tavily via Pi Web Access',
            subtitle='Tavily receives short search topics, not the conversation or the child’s age. Its terms restrict input about children and its privacy policy says it is not intended for under-18s. Keep it off unless the applicable account terms explicitly allow this use. Approved image hosts receive image requests; pictures are not saved.', subtitle_lines=0))
        self.tavily = self.switch(online, 'I verified Tavily eligibility; allow Tavily search', self.old.tavily)

        for field, title in self.MODEL_FIELDS.items():
            row = Adw.ExpanderRow(title=title, subtitle='Loading available Pi models…')
            drop = Gtk.DropDown(enable_search=True, hexpand=True)
            drop.set_size_request(190, -1)
            self.row(row, 'Model', drop)
            settings.append(row)
            self.checks[field] = (row, drop)
            drop.connect('notify::selected', self.changed_model)
        self.fill_models([], None, loading=True)
        self.changed()
        background(models, self.fill_models)

    @staticmethod
    def row(parent, title, widget):
        row = Adw.ActionRow(title=title)
        widget.set_valign(Gtk.Align.CENTER)
        row.add_suffix(widget)
        parent.add_row(row)
        return row

    def switch(self, parent, title, value):
        widget = Gtk.Switch(active=value)
        widget.connect('notify::active', self.changed)
        row = self.row(parent, title, widget)
        row.set_activatable_widget(widget)
        return widget

    def fill_models(self, available, error, loading=False):
        if self.closed:
            return
        self.updating = True
        self.models = available or []
        for field, (row, combo) in self.checks.items():
            prior = self.model_choice(field) if hasattr(self, f'{field}_ids') else getattr(self.old, field)
            ids = ['', *self.models]
            labels = ['Not selected', *self.models]
            if prior and prior not in ids:
                ids.append(prior)
                labels.append(f'{prior} · Unavailable')
            setattr(self, f'{field}_ids', ids)
            combo.set_model(Gtk.StringList.new(labels))
            combo.set_selected(ids.index(prior))
            row.set_subtitle('Loading available Pi models…' if loading else (
                f'{prior} · Unavailable; saved choice preserved' if prior and prior not in self.models else prior or 'Choose an authenticated model'))
        self.updating = False
        if error:
            self.feedback.set_label('Could not load Pi models. Check the local Pi installation and login; offline Play is unaffected.')

    def model_choice(self, field):
        index = self.checks[field][1].get_selected()
        choices = getattr(self, f'{field}_ids', ())
        return choices[index] if index < len(choices) else ''

    def changed_model(self, *_):
        if self.updating or not hasattr(self, 'tavily'):
            return
        self.eligible.set_active(False)
        for field, (row, _) in self.checks.items():
            choice = self.model_choice(field)
            row.set_subtitle((f'{choice} · Unavailable' if choice not in self.models else choice) if choice else 'Choose an authenticated model')
        self.changed()

    def value(self):
        selections = {f: self.model_choice(f) for f in self.MODEL_FIELDS}
        eligible = tuple(dict.fromkeys(v for v in selections.values() if v)) if self.eligible.get_active() else ()
        return Preferences(age=self.age.get_value_as_int(), online=self.online.get_active(), tavily=self.tavily.get_active(),
                           eligible_models=eligible, **selections)

    def changed(self, *_):
        if not hasattr(self, 'tavily') or self.updating:
            return
        try:
            self.dirty = self.value() != self.old
        except ValueError:
            self.dirty = True
        self.save_button.set_sensitive(self.dirty and not self.window.settings_error)
        self.dialog.set_can_close(not self.dirty)
        if self.window.settings_error:
            self.feedback.set_label(self.window.settings_error + ' The file was not changed.')

    def dirty_close(self, *_):
        ask(self.window, 'Discard unsaved settings?', 'Your saved settings will stay as they were.', 'Discard changes', self.dialog.force_close)

    def save(self, *_):
        try:
            value = self.value()
            value.save()
        except (OSError, ValueError) as exc:
            self.feedback.set_label(f'Not saved: {exc}')
            return
        self.old = value
        self.window.preferences = value
        self.changed()
        self.feedback.set_label('Saved. New sessions will use these settings.')
