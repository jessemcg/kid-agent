from gi.repository import Adw, GLib, Gtk, Pango

from .assets import thumbnail
from .common import background, button, clear, flow_add, section, text, vbox, view_title


class Play:
    def __init__(self, window):
        self.window = window
        page = self.page = vbox(18)
        page.append(view_title('play'))
        self.status = vbox(6)
        self.completion = vbox(6)
        self.completion.set_visible(False)
        self.completion_project = self.toast = None
        self.cards = vbox(13)
        page.append(self.completion)
        page.append(self.status)
        page.append(self.cards)
        self.scroll = section(page)
        self.viewport = self.scroll.get_child()
        self.viewport.set_scroll_to_focus(True)
        self.widget = Adw.ToastOverlay(child=self.scroll)
        self.widget.connect('map', lambda *_: self.visibility())
        self.widget.connect('unmap', lambda *_: self.visibility())
        self.generation = 0  # Whether this shelf has been loaded this library generation.
        self.in_flight = self.queued = False
        self.poll = 0
        self.deleted = None
        self.rows = {}
        self.actions = {}
        self.status_key = None
        self.reveal_request = None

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
        else:
            self.cancel_reveal()

    def poll_shared(self):
        if (not self.widget.get_mapped() or self.window.stack.get_visible_child_name() != 'play'
                or self.window.closing or not self.window.catalog.shared):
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
        self.cancel_reveal()
        self.clear_completion()
        clear(self.status)
        clear(self.cards)
        self.visibility()

    @staticmethod
    def saved_message(result):
        title = result.game.title
        if result.history_pending:
            return f'{title} is saved. Version history is pending. Press Play to try it.'
        return f'{title} is saved. Press Play to try it.'

    def clear_completion(self):
        if self.toast:
            self.toast.dismiss()
        self.toast = self.completion_project = None
        self.completion.set_visible(False)
        clear(self.completion)

    def saved(self, result, imported, *, reveal):
        self.clear_completion()
        self.completion_project = result.game.id
        message = text(self.saved_message(result), 'heading')
        message.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.completion.append(message)
        if imported:
            credits = imported.credits
            details = vbox(5)
            for value in (f'Source: {credits.source}', f'Commit: {credits.commit}', f'License: {credits.license}',
                          ('Builder observed: ' if imported.observed else '') + imported.test_result):
                label = text(value)
                label.set_selectable(True)
                label.set_max_width_chars(1)
                label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                details.append(label)
            self.completion.append(Gtk.Expander(label='Import details', child=details))
        self.completion.set_visible(True)
        if reveal:
            self.reveal_request = (result.game.id, self.window.library_generation)
            self.window.stack.set_visible_child_name('play')  # Mapping requests a fresh scan.
            self.toast = Adw.Toast.new(self.saved_message(result))
            self.widget.add_toast(self.toast)
        else:
            self.refresh_if_loaded()

    def cancel_reveal(self):
        self.reveal_request = None

    def return_to(self, project):
        if (self.widget.get_mapped() and self.window.stack.get_visible_child_name() == 'play'
                and not self.window.get_visible_dialog()):
            self.reveal_request = (project, self.window.library_generation)
            self.reveal_mapped()
            if self.reveal_request and not self.in_flight:
                self.refresh()

    def reveal_mapped(self, *, final_scan=False):
        request = self.reveal_request
        if request is None:
            return
        project, library = request
        row = self.rows.get(project)
        if not row or not getattr(row[0][0], 'kept', False) or not row[2]:
            if final_scan:
                self.cancel_reveal()
            return
        widget, control = row[1], row[2][0]

        def focus_mapped():
            if self.reveal_request is not request:
                return False
            if (not self.widget.get_mapped() or library != self.window.library_generation or self.window.closing
                    or self.window.stack.get_visible_child_name() != 'play' or self.window.get_visible_dialog()
                    or self.window.player or self.window.launching):
                self.cancel_reveal()
                return False
            if self.actions.get(project) is not control or not control.get_mapped():
                return False  # A replacement row has its own queued reveal.
            self.cancel_reveal()
            if control.grab_focus():
                self.window.set_focus_visible(True)
                # Focus can be set before allocation. Wait briefly for the
                # scroll extents without requiring an unobscured window frame.
                attempts = 0

                def scroll_to_card():
                    nonlocal attempts
                    if (self.window.get_focus() is not control or not control.get_mapped()
                            or self.window.get_visible_dialog() or library != self.window.library_generation
                            or self.window.stack.get_visible_child_name() != 'play'):
                        return False
                    ok, bounds = widget.compute_bounds(self.viewport.get_child())
                    adj = self.scroll.get_vadjustment()
                    if ok and bounds.get_height() > 0 and adj.get_page_size() > 0:
                        bottom = bounds.get_y() + bounds.get_height()
                        if bottom <= adj.get_upper() + 1:
                            adj.clamp_page(bounds.get_y(), bottom)
                            return False
                    attempts += 1
                    return attempts < 30

                if scroll_to_card():
                    GLib.timeout_add(16, scroll_to_card)
            return False

        if widget.get_mapped():
            GLib.idle_add(focus_mapped)
        else:
            def mapped(widget):
                widget.disconnect(handler)
                GLib.idle_add(focus_mapped)

            handler = widget.connect('map', mapped)

    def refresh_if_loaded(self):
        if self.generation:
            self.refresh()

    def refresh(self, *, deleted=None):
        if self.window.closing:
            return
        if deleted is not None:
            self.deleted = deleted
            if deleted == self.completion_project:
                self.clear_completion()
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
            else:
                self.reveal_mapped(final_scan=True)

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
        if ((deleted is not None or recovery) and self.window.stack.get_visible_child_name() == 'play'
                and not self.window.get_visible_dialog()):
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
                self.cancel_reveal()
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
