from gi.repository import Adw, Gtk

from ..agent.pi import PiError, models
from ..settings import Preferences, THINKING_LEVELS, WIKIPEDIA_MODES
from .common import ask, background, button, section, text, vbox


class Settings:
    MODEL_FIELDS = {'tutor': 'Tutor model', 'planner': 'Game planner model', 'builder': 'Game builder model'}
    EFFORT_LABELS = ['Off', 'Minimal', 'Low', 'Medium', 'High', 'Extra high', 'Maximum']

    def __init__(self, window):
        self.window = window
        self.old = window.preferences
        self.models = {}
        self.eligible_models = self.old.eligible_models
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
        column.append(text('Kid Agent does not ask for a name or birth date. Changes apply to new sessions.'))
        settings = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        settings.add_css_class('boxed-list')
        column.append(settings)
        self.catalog_status = text('Loading available Pi models…', 'caption')
        column.append(self.catalog_status)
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

        age = Adw.ExpanderRow(title='Child age', subtitle='Used to choose words and examples · 8 to 12')
        settings.append(age)
        self.age = Gtk.SpinButton.new_with_range(8, 12, 1)
        self.age.set_value(self.old.age)
        self.age.connect('value-changed', self.changed)
        self.row(age, 'Age in years', self.age)

        for field, title in self.MODEL_FIELDS.items():
            row = Adw.ExpanderRow(title=title, subtitle='Loading available Pi models…', expanded=(field == 'tutor'))
            drop = Gtk.DropDown(enable_search=True, hexpand=True)
            drop.set_size_request(190, -1)
            self.row(row, 'Model', drop)
            effort = Gtk.DropDown.new_from_strings(self.EFFORT_LABELS)
            effort.set_selected(THINKING_LEVELS.index(getattr(self.old, f'{field}_thinking')))
            effort_row = self.row(row, 'Reasoning effort', effort)
            settings.append(row)
            self.checks[field] = (row, drop)
            self.efforts[field] = (effort_row, effort)
            drop.connect('notify::selected', self.changed_model, field)
            effort.connect('notify::selected', self.changed)

        online = Adw.ExpanderRow(title='Online features', subtitle='Off by default · Play works without an account')
        settings.append(online)
        online.add_row(Adw.ActionRow(title='Automatic Learn starters',
            subtitle='With an eligible Tutor enabled, first opening Learn or resetting it can send one separate request with age guidance and three educational themes. It never includes a draft, question or answer, and uses no search or pictures.', subtitle_lines=0))
        online.add_row(Adw.ActionRow(title='When a child asks or creates',
            subtitle='The selected chat services receive submitted questions, age guidance, and relevant game or evidence content. Follow-up suggestions come with the answer, not from a separate request. Services may retain data or charge the account. Conversations are temporary here; kept games and settings stay on this computer.', subtitle_lines=0))
        online.add_row(Adw.ActionRow(title='Verify eligibility with each provider',
            subtitle='An adult account or a checkbox does not grant permission for child use. Leave online features off if any terms are unclear. Never send identifying details.', subtitle_lines=0))
        self.online = self.switch(online, 'Allow selected model services', self.old.online)
        selection = {getattr(self.old, field) for field in self.MODEL_FIELDS} - {''}
        self.eligible = self.switch(online, 'I verified these specific model accounts and terms for this use',
                                    bool(selection and selection.issubset(self.eligible_models)), self.changed_eligibility)
        wiki = Adw.ComboRow(title='Wikipedia for Learn',
            subtitle='Wikimedia receives short screened topics and ordinary connection data, not the child’s age, full question, draft, answer or history. Commons is not curated for children; filtering is not a guarantee.',
            model=Gtk.StringList.new(['Off', 'Articles only', 'Articles and pictures']))
        wiki.set_selected(WIKIPEDIA_MODES.index(self.old.wikipedia))
        wiki.connect('notify::selected', self.changed)
        online.add_row(wiki)
        self.wikipedia = wiki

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

    def switch(self, parent, title, value, changed=None):
        widget = Gtk.Switch(active=value)
        widget.connect('notify::active', changed or self.changed)
        row = self.row(parent, title, widget)
        row.set_activatable_widget(widget)
        return widget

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
            status = 'Choose your Pi models above, then verify the selected accounts in Online features before enabling them.'
        self.catalog_status.set_label(status)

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
        self.eligible_models = ()
        self.eligible.set_active(False)
        self.efforts[field][1].set_selected(0)
        self.describe_model(field)
        self.updating = False
        self.changed()

    def changed_eligibility(self, *_):
        if self.updating:
            return
        selected = (self.model_choice(f) for f in self.MODEL_FIELDS)
        self.eligible_models = tuple(dict.fromkeys(m for m in selected if m)) if self.eligible.get_active() else ()
        self.changed()

    def value(self):
        selections = {f: self.model_choice(f) for f in self.MODEL_FIELDS}
        efforts = {f'{f}_thinking': THINKING_LEVELS[effort.get_selected()] for f, (_, effort) in self.efforts.items()}
        return Preferences(age=self.age.get_value_as_int(), online=self.online.get_active(),
                           wikipedia=WIKIPEDIA_MODES[self.wikipedia.get_selected()], eligible_models=self.eligible_models,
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
