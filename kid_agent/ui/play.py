from gi.repository import GLib, Gtk, Pango

from .assets import thumbnail
from .common import background, button, clear, flow_add, section, text, vbox, view_title


class Play:
    def __init__(self, window):
        self.window = window
        page = self.page = vbox(18)
        page.append(view_title('play'))
        self.status = vbox(6)
        self.cards = vbox(13)
        page.append(self.status)
        page.append(self.cards)
        self.widget = section(page)
        self.widget.connect('map', lambda *_: self.visibility())
        self.widget.connect('unmap', lambda *_: self.visibility())
        self.generation = 0  # Whether this shelf has been loaded this library generation.
        self.in_flight = self.queued = False
        self.poll = 0
        self.deleted = None
        self.rows = {}
        self.actions = {}
        self.status_key = None

    def stop_poll(self):
        if self.poll:
            GLib.source_remove(self.poll)
            self.poll = 0

    def visibility(self):
        self.stop_poll()
        if self.widget.get_mapped() and not self.window.closing:
            self.refresh()
            if self.window.catalog.shared:
                self.poll = GLib.timeout_add(5000, self.poll_shared)

    def poll_shared(self):
        if not self.widget.get_mapped() or self.window.closing or not self.window.catalog.shared:
            self.poll = 0
            return False
        if not self.in_flight:
            self.refresh()
        return True

    def switched(self):
        self.stop_poll()
        self.generation = 0
        self.queued = False
        self.deleted = None
        self.rows.clear()
        self.actions.clear()
        self.status_key = None
        clear(self.status)
        clear(self.cards)
        self.visibility()

    def refresh_if_loaded(self):
        if self.generation:
            self.refresh()

    def refresh(self, *, deleted=None):
        if self.window.closing:
            return
        if deleted is not None:
            self.deleted = deleted
        if self.in_flight:
            self.queued = True
            return
        self.generation += 1
        self.in_flight = True
        catalog = self.window.catalog
        generation = self.window.library_generation

        def scan():
            if catalog.shared:
                games, problems, art = catalog.scan()
                return games, problems, art, ()
            games, errors = catalog.projects()
            return games, {}, {}, tuple(errors)

        def show(value, error):
            self.in_flight = False
            if self.window.closing:
                return
            if self.window.current_library(catalog, generation):
                self.show(value, error)
            if self.queued:
                self.queued = False
                self.refresh()

        background(scan, show)

    def show(self, value, error):
        games, problems, art, errors = value or ([], {}, {}, ())
        old_actions = list(self.actions)
        focus = self.window.get_focus()
        recovery = None
        deleted, self.deleted = self.deleted, None
        index = old_actions.index(deleted) if deleted in old_actions else 0
        desired = {game.id: (game, art.get(game.id)) for game in games}
        desired.update((key, (message, None)) for key, message in problems.items())
        for key, (old_value, widget, controls) in list(self.rows.items()):
            if desired.get(key) != old_value:
                for i, control in enumerate(controls):
                    if focus is control or (focus and focus.is_ancestor(control)):
                        recovery = (key, i)
                self.cards.remove(widget)
                del self.rows[key]
        previous = None
        self.actions = {}
        for key, item in desired.items():
            if key not in self.rows:
                if key in problems:
                    notice = text(problems[key], 'error')
                    notice.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    widget, controls = notice, []
                else:
                    widget, controls = self.card(item[0])
                self.rows[key] = item, widget, controls
                self.cards.insert_child_after(widget, previous)
            else:
                _, widget, controls = self.rows[key]
                if widget.get_prev_sibling() is not previous:
                    self.cards.reorder_child_after(widget, previous)
            if controls:
                self.actions[key] = controls[0]
            previous = widget

        status_key = (str(error) if error else None, bool(desired), errors)
        if status_key != self.status_key:
            self.status_key = status_key
            clear(self.status)
            if error:
                notice = text(str(error), 'error')
                notice.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                self.status.append(notice)
                for label, action in [('Retry', self.refresh), ('Parent settings', self.window.settings)]:
                    control = button(label, lambda _, action=action: action())
                    control.set_halign(Gtk.Align.START)
                    self.status.append(control)
            elif not desired and not errors:
                self.status.append(text('Games you save in Create will show up here.', 'dim-label'))
                create = button('Create a game', self.bound(lambda _: self.window.create.select(None)), suggest=True)
                create.set_halign(Gtk.Align.START)
                self.status.append(create)
            for line in errors:
                self.status.append(text(line, 'error'))
        if (deleted is not None or recovery) and not self.window.get_visible_dialog():
            controls = self.rows.get(recovery[0], (None, None, []))[2] if recovery else []
            choices = list(self.actions.values())
            target = (controls[min(recovery[1], len(controls) - 1)] if controls else
                      choices[min(index, len(choices) - 1)] if choices else self.status.get_last_child())
            if target and target.get_mapped():
                target.grab_focus()

    def bound(self, action):
        catalog, generation = self.window.catalog, self.window.library_generation

        def dispatch(control):
            if control.get_root() and self.window.current_library(catalog, generation):
                action(control)

        return dispatch

    def card(self, game):
        card = vbox(8)
        card.add_css_class('game-card')
        upper = Gtk.Box(spacing=13)
        upper.append(thumbnail(game, 88, 65))
        labels = vbox(4)
        for value, style in ((game.title, 'title-3'), (game.goal, None), (game.controls, 'dim-label')):
            label = text(value, style)
            label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            labels.append(label)
        if not game.kept:
            labels.append(text('Unfinished', 'dim-label'))
        upper.append(labels)
        card.append(upper)
        actions = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=4)
        modify = button('Modify' if game.kept else 'Continue',
                        self.bound(lambda _: self.window.create.select(game)), suggest=not game.kept)
        choices = []
        if game.kept:
            choices.append((button('Play', self.bound(lambda b: self.window.play_game(game, b)), suggest=True), 'Play'))
        delete = button('Delete…', self.bound(lambda b: self.window.delete_game(game, b)))
        delete.add_css_class('flat')
        choices += [(modify, modify.get_label()), (delete, 'Delete')]
        for action, verb in choices:
            action.update_property([Gtk.AccessibleProperty.LABEL], [f'{verb} {game.title}'])
            flow_add(actions, action)
        card.append(actions)
        return card, [control for control, _ in choices]
