"""Shared conversation layout, role-scoped VTE and turn-scoped presentation."""
from dataclasses import dataclass
import os
from queue import Full
import signal
from typing import Callable
from uuid import uuid4

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango, Vte

from ..agent.bridge import Bridge
from .answer_table_view import install_tables
from .common import background, button, clear, conversation_layout, pill, pill_flow, scrolled, text, vbox
from .game_prompt import GamePrompt, PromptBox
from .markdown import append, parts, tag_buffer
from .visual_answer import VisualAnswer

PHOTO_SIZE = 215

# Match Prose's terminal colors without tying VTE to the Answer reader or to Prose at runtime.
_TERMINAL_DARK = ('#f2f4f8', '#3d3d3d')
_TERMINAL_LIGHT = ('#20242c', '#f5f5f5')
_TERMINAL_PALETTE = (
    '#2e3436', '#cc0000', '#4e9a06', '#c4a000', '#3465a4', '#75507b', '#06989a', '#d3d7cf',
    '#555753', '#ef2929', '#8ae234', '#fce94f', '#729fcf', '#ad7fa8', '#34e2e2', '#eeeeec',
)


def _terminal_rgba(spec):
    color = Gdk.RGBA()
    color.parse(spec)
    return color


def _apply_terminal_colors(terminal, *_):
    foreground, background = _TERMINAL_DARK if Adw.StyleManager.get_default().get_dark() else _TERMINAL_LIGHT
    terminal.set_colors(_terminal_rgba(foreground), _terminal_rgba(background),
                        [_terminal_rgba(spec) for spec in _TERMINAL_PALETTE])


class AnswerText(Gtk.TextView):
    """A selectable card sized to its last laid-out line, not an inner reader."""

    def __init__(self):
        super().__init__(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                         top_margin=2, bottom_margin=2, pixels_below_lines=3, hexpand=True)
        self._fit_idle = 0
        self.add_css_class('conversation-text')

    def do_size_allocate(self, width, height, baseline):
        Gtk.TextView.do_size_allocate(self, width, height, baseline)
        self._schedule_fit()

    def do_snapshot(self, snapshot):
        Gtk.TextView.do_snapshot(self, snapshot)
        # GTK redraws when it validates newly wrapped/styled lines, even when
        # the adjustment hasn't changed (e.g. shorter text after a font change).
        self._schedule_fit()

    def _schedule_fit(self):
        if not self._fit_idle and self.get_mapped():
            self._fit_idle = GLib.idle_add(self._fit)

    def _fit(self):
        self._fit_idle = 0
        if self.get_mapped() and self.get_width() > 0:
            top, height = self.get_line_yrange(self.get_buffer().get_end_iter())
            wanted = top + height + self.get_top_margin() + self.get_bottom_margin()
            if wanted != self.props.height_request:
                self.set_size_request(-1, wanted)
        return False


class SessionTerminal(Vte.Terminal):
    def __init__(self, *, interactive):
        super().__init__(hexpand=True, vexpand=True, input_enabled=interactive, focusable=True,
                         allow_hyperlink=False, scrollback_lines=2500)
        self.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION],
                             ['Interactive Pi terminal', 'Type directly into Pi. Shell commands run as your Linux user.']
                             if interactive else ['Read-only Pi terminal', 'Select text and press Control+C to copy.'])

        actions = Gio.SimpleActionGroup()
        copy = Gio.SimpleAction.new('copy', None)
        copy.connect('activate', self._copy_selection)
        copy.set_enabled(False)
        self.connect('selection-changed', lambda terminal: copy.set_enabled(terminal.get_has_selection()))
        actions.add_action(copy)
        select_all = Gio.SimpleAction.new('select-all', None)
        select_all.connect('activate', lambda *_: self.select_all())
        actions.add_action(select_all)
        self.insert_action_group('pi-output', actions)

        menu = Gio.Menu()
        menu.append('Copy', 'pi-output.copy')
        if interactive:
            paste = Gio.SimpleAction.new('paste', None)
            paste.connect('activate', lambda *_: self.paste_clipboard())
            actions.add_action(paste)
            menu.append('Paste', 'pi-output.paste')
        menu.append('Select All', 'pi-output.select-all')
        self.set_context_menu_model(menu)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._key_pressed)
        self.add_controller(keys)

    def _copy_selection(self, *_):
        if selection := self.get_text_selected(Vte.Format.TEXT):
            self.get_clipboard().set(selection)

    def _key_pressed(self, _controller, key, _code, state):
        mods = state & Gtk.accelerator_get_default_mod_mask()
        ctrl, shift = Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK
        if self.get_input_enabled():
            if mods == ctrl | shift and Gdk.keyval_to_lower(key) in (Gdk.KEY_c, Gdk.KEY_v):
                self.activate_action('pi-output.copy' if Gdk.keyval_to_lower(key) == Gdk.KEY_c else 'pi-output.paste', None)
                return True
            return False  # Native editor owns Enter, Tab, Ctrl+C, Escape, slash and bang commands.
        if Gdk.keyval_to_lower(key) == Gdk.KEY_c and mods in (ctrl, ctrl | shift):
            self.activate_action('pi-output.copy', None)
        elif key == Gdk.KEY_a and mods == ctrl:
            self.activate_action('pi-output.select-all', None)
        elif key in (Gdk.KEY_Tab, Gdk.KEY_KP_Tab, Gdk.KEY_ISO_Left_Tab) and mods in (0, shift):
            # VTE consumes Tab even in read-only mode. Move GTK focus instead.
            if root := self.get_root():
                backward = key == Gdk.KEY_ISO_Left_Tab or mods == shift
                root.emit('move-focus', Gtk.DirectionType.TAB_BACKWARD if backward else Gtk.DirectionType.TAB_FORWARD)
        elif key in (Gdk.KEY_Escape, Gdk.KEY_Menu) or (key == Gdk.KEY_F10 and mods == shift):
            return False  # Let GTK dismiss popovers and VTE open its context menu.
        return True  # No typing or paste shortcuts; VTE input stays disabled for all other paths.


@dataclass(eq=False, frozen=True)
class Presentation:
    question: str | None
    on_failure: Callable[[str], None] | None = None
    from_choice: bool = False
    stop_immediately: bool = False


class Conversation:
    def __init__(self, window, submit, reset, *, initial, followup, reset_label,
                 page_title, composer_heading=None, context=None, explore=False, direct_submit=None,
                 answer_action=None, import_submit=None, visuals=False):
        self.window, self.submit_callback, self.reset_callback = window, submit, reset
        self.answer_action = answer_action
        self.initial, self.followup = initial, followup
        self.explore, self.compact, self.read_position = explore, False, 0
        self.saved_edit = self.guided_edit = self.narrow_composer = self.fresh_create = False
        self.import_button = None
        box = self.box = vbox(7)
        self.widget = conversation_layout(box)
        box.append(page_title)
        self.stack = Gtk.Stack(vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.tabs = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.START)
        self.tab_row = Gtk.Box(spacing=6)
        self.tab_row.append(self.tabs)
        box.append(self.tab_row)
        box.append(self.stack)
        self.composer_group = vbox(5 if explore else 8)
        self.composer_group.set_margin_top(8)
        box.insert_child_after(self.composer_group, self.tab_row)
        self.reading = vbox(12)
        self.reading.set_margin_bottom(8)
        self.answer = AnswerText()
        self.card = vbox()
        self.card.add_css_class('conversation-card')
        self.card.set_valign(Gtk.Align.START)
        self.card.set_hexpand(True)
        self.visual = VisualAnswer(self) if visuals else None
        if answer_action is not None:
            self.question = AnswerText()
            self.question_header = Gtk.Box(spacing=5, visible=False, margin_bottom=8)
            self.question_header.append(self.question)
            actions = Gtk.Box(spacing=4, halign=Gtk.Align.END, valign=Gtk.Align.START)
            actions.append(answer_action.button)
            if self.visual:
                actions.append(self.visual.action)
            self.question_header.append(actions)
            self.card.append(self.question_header)
            self.card.append(answer_action.feedback)
        if self.visual:
            self.card.append(self.visual.notice)
        self.card.append(self.answer)
        if self.visual:
            self.card.append(self.visual.widget)
        self.answer_note = text('', 'dim-label')
        self.answer_note.set_visible(False)
        self.card.append(self.answer_note)
        self.references = Gtk.MenuButton(label='References', halign=Gtk.Align.START,
                                         always_show_arrow=False, visible=False)
        self.references.add_css_class('reference-pill')
        self.reference_list = vbox(10)
        # GTK selects a selectable label's text when it receives initial focus.
        # Focus the list on opening; the labels remain available for manual copying.
        self.reference_list.set_focusable(True)
        self.reference_popover = Gtk.Popover()
        pane = scrolled(self.reference_list)
        # With horizontal scrolling disabled, the viewport measures its child.
        # Give it a readable line width without forcing a wide popup on small windows.
        def size_references(*_):
            width = self.widget.get_root().get_width()
            pane.set_size_request(min(460, max(1, width - 56)), -1)
        self.reference_popover.connect('show', size_references)
        def open_references(*_):
            self.reference_list.grab_focus()
            label = self.reference_list.get_first_child()
            while label:
                label.select_region(0, 0)
                label = label.get_next_sibling()
        self.reference_popover.connect_after('show', open_references)
        pane.set_max_content_height(240)
        pane.set_propagate_natural_height(True)
        self.reference_popover.set_child(pane)
        self.references.set_popover(self.reference_popover)
        self.card.append(self.references)
        self.sources = ()
        self.picture_reference = None
        self.picture_dialog = None
        self.picture_reserved = self.narrow_picture = False
        self.answer_area = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.answer_area.append(self.card)
        self.picture_area = vbox(6)
        self.picture_area.set_valign(Gtk.Align.START)
        self.answer_area.append(self.picture_area)
        self.reading.append(self.answer_area)
        self.choices = pill_flow()
        self.choice_labels = ()
        if explore:
            self.explore_group = vbox(5)
            self.composer_group.append(self.explore_group)
            self.explore_heading = text('Pick a question', 'heading')
            self.explore_group.append(self.explore_heading)
            self.finding = text('Finding questions…', 'dim-label')
            self.finding.set_accessible_role(Gtk.AccessibleRole.STATUS)
            self.finding.set_visible(False)
            self.explore_group.append(self.finding)
            self.explore_group.append(self.choices)
        else:
            self.choice_group = vbox(5)
            self.choice_heading = text('Pick one', 'heading')
            self.choice_heading.set_accessible_role(Gtk.AccessibleRole.HEADING)
            self.choice_group.append(self.choice_heading)
            self.choice_group.append(self.choices)
            self.reading.append(self.choice_group)
        if context:
            self.reading.append(context)
        self.answer_scroll = scrolled(Gtk.Viewport(child=self.reading, scroll_to_focus=True))
        self.stack.add_titled(self.answer_scroll, 'answer', 'Answer')
        self.terminal_area = vbox()
        self.terminal_area.add_css_class('conversation-card')
        self.terminal_area.set_overflow(Gtk.Overflow.HIDDEN)
        self.stack.add_titled(self.terminal_area, 'pi', 'Terminal')
        if answer_action is not None:
            self.stack.connect('notify::visible-child-name', self._answer_view_changed)

        status_row = Gtk.Box(spacing=6, accessible_role=Gtk.AccessibleRole.STATUS)
        self.spinner = Gtk.Spinner(valign=Gtk.Align.CENTER, visible=False)
        self.status = text('', 'caption')
        self.status.connect('notify::label', lambda label, _: status_row.set_visible(bool(label.get_label())))
        status_row.append(self.spinner)
        status_row.append(self.status)
        status_row.set_visible(False)
        box.append(status_row)
        if explore:
            self.entry = Gtk.Entry(placeholder_text='Your own question…', max_length=6000, hexpand=True, width_chars=4)
            self.entry.update_property([Gtk.AccessibleProperty.LABEL], ['Your own question'])
            self.entry.connect('activate', self.send)
        else:
            self.entry = GamePrompt('Your game idea', initial, self.send)
        self.send_button = button(initial, self.send, suggest=True)
        self.reset_button = button(reset_label, self.request_reset, suggest=explore)
        self.tabs.remove_css_class('linked')
        self.tabs.add_css_class('conversation-tabs')
        self.tabs.set_valign(Gtk.Align.CENTER)
        self.tabs.get_layout_manager().set_spacing(8)
        self.tabs.set_hexpand(True)
        if explore:
            self.composer = Gtk.Box(spacing=6)
            self.composer.append(self.entry)
            self.composer.append(self.send_button)
            self.composer_group.prepend(self.composer)
            self.reset_button.set_tooltip_text('Clear this chat and get new questions.')
            self.reset_button.get_child().set_wrap(False)
            actions = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.BOTH)
            for action in (self.send_button, self.reset_button):
                actions.add_widget(action)
                action.set_valign(Gtk.Align.CENTER)
            self.tab_row.append(self.reset_button)
            self.stop_button = None
        else:
            self.action_row = vbox(6)
            self.action_row.set_halign(Gtk.Align.START)
            self.action_row.set_valign(Gtk.Align.CENTER)
            self.action_row.add_css_class('create-actions')
            self.action_row.append(self.send_button)
            self.direct_button = button('Make this change', direct_submit, suggest=False)
            self.action_row.append(self.direct_button)
            if import_submit is not None:
                self.import_button = button('Import game', lambda _: import_submit(self.entry.get_text().strip()))
                self.action_row.append(self.import_button)
                self.import_hint = text('When ready, the imported game will be saved in Play.', 'dim-label')
                self.import_hint.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            self.composer = PromptBox(self.entry, self.action_row)
            self.composer_group.append(composer_heading)
            self.composer_group.append(self.composer)
            self.stop_button = button('Stop', self.stop)
            self.status.set_hexpand(True)
            self.status.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            status_row.append(self.stop_button)
            self.entry.get_buffer().connect('changed', lambda *_: self._create_actions())
        if not explore and self.import_button:
            self.composer_group.append(self.import_hint)
        tab_height = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        if explore:
            tab_height.add_widget(self.reset_button)
        for tab in self.tabs:
            tab.add_css_class('flat')
            tab_height.add_widget(tab)
        self._space_composer()

        self.terminal = self.bridge = self.pid = self.cancellable = None
        self.epoch = self.turn = 0  # Pi connection and protocol turn only
        self.active = self.displayed = None  # Presentation identities outlive a settled connection
        self.current = self.pending = self.visual_request = None
        self.ready = self.stop_requested = self.locked = self.closed = False
        self.show_terminal_placeholder()
        self.empty_answer()
        self.set_choices(())
        self.clear_picture()
        self.update()

    def _answer_view_changed(self, *_):
        if self.stack.get_visible_child_name() != 'answer':
            self.answer_action.invalidate()
            if self.visual:
                self.visual.cancel_pending()

    @property
    def busy(self):
        return self.active is not None

    def empty_answer(self):
        self.answer.get_buffer().set_text('Your conversation will appear here.')
        self.answer.add_css_class('dim-label')
        self.answer_note.set_visible(False)
        self.answer_area.set_visible(False)

    def show_terminal_placeholder(self):
        clear(self.terminal_area)
        desc = text('When Pi starts, you’ll see what it’s doing here.', 'dim-label')
        desc.set_margin_top(8)
        self.terminal_area.append(desc)

    def narrow(self, value):
        self.narrow_picture = value
        self.answer_area.set_orientation(Gtk.Orientation.VERTICAL if value else Gtk.Orientation.HORIZONTAL)
        self.narrow_composer = value
        if self.answer_action is not None:
            self.question_header.set_orientation(Gtk.Orientation.VERTICAL if value else Gtk.Orientation.HORIZONTAL)
        self._picture_layout()
        if not self.explore:
            self._create_actions()

    def _picture_layout(self):
        has_picture = self.picture_area.get_first_child() is not None
        wide = not self.narrow_picture
        self.picture_area.set_size_request(PHOTO_SIZE if wide else -1, -1)
        self.picture_area.set_visible((has_picture or (wide and self.picture_reserved)) and not (self.visual and self.visual.mode))

    def _space_composer(self):
        # Wide: both pages follow the composer. Compact: the composer scrolls
        # inside Answer, while the terminal follows the tab row directly.
        gap = 16 if self.compact else 24
        outside = gap - self.box.get_spacing()
        self.stack.set_margin_top(0 if self.compact else outside)
        self.composer_group.set_margin_bottom(gap - self.reading.get_spacing() if self.compact else 0)
        self.terminal_area.set_margin_top(outside if self.compact else 0)

    def set_compact(self, compact):
        was_compact, self.compact = self.compact, compact
        self._space_composer()
        if compact == was_compact:
            return
        group = self.composer_group
        focus = self.window.get_focus()
        restore = focus and focus.is_ancestor(group)
        group.get_parent().remove(group)
        if not self.explore:
            self.entry.height_limit = self.answer_scroll.get_vadjustment() if compact else None
        if compact:
            self.reading.prepend(group)
        else:
            self.box.insert_child_after(group, self.tab_row)
        if restore and group.get_mapped():
            focus.grab_focus()
        self.update()

    def update(self):
        can_edit = not (self.busy or self.locked or self.closed)
        self.entry.set_sensitive(can_edit)
        self.send_button.set_sensitive(can_edit)
        self.choices.set_sensitive(can_edit)
        if self.answer_action is not None:
            # Both presentations share the same Read aloud control and spoken answer.
            self.answer_action.set_available(can_edit and self.displayed is not None)
        if self.visual:
            self.visual.update()
        if self.explore:
            self.send_button.set_label(self.followup if self.displayed else self.initial)
            self.explore_heading.set_label('Explore next' if self.displayed else 'Pick a question')
            parent = self.explore_group.get_parent()
            target = self.reading if self.displayed else self.composer_group
            if parent is not target:
                parent.remove(self.explore_group)
                target.insert_child_after(self.explore_group, self.answer_area if self.displayed else self.composer)
        else:
            self._create_actions()
        self.spinner.set_visible(self.busy)
        self.spinner.set_spinning(self.busy)

    def set_saved_edit(self, *, saved, guided, fresh=False):
        self.saved_edit, self.guided_edit, self.fresh_create = saved, guided, fresh
        self.update()

    def _create_actions(self):
        offer_direct = self.saved_edit and not self.guided_edit
        send_label = self.followup if self.displayed else self.initial
        send_label = 'Plan it' if offer_direct else send_label
        self.send_button.set_label(send_label)
        self.entry.describe_shortcut(send_label)
        self.direct_button.set_visible(offer_direct and not self.locked)
        self.direct_button.set_sensitive(self.send_button.get_sensitive() and bool(self.entry.get_text().strip()))
        offer_import = bool(self.import_button and self.fresh_create and not (self.locked or self.busy or self.displayed))
        if self.import_button:
            self.import_button.set_visible(offer_import)
            self.import_button.set_sensitive(self.send_button.get_sensitive() and bool(self.entry.get_text().strip()))
            self.import_hint.set_visible(offer_import)
        self.composer.set_orientation(Gtk.Orientation.VERTICAL if self.narrow_composer else Gtk.Orientation.HORIZONTAL)
        self.stop_button.set_visible(self.busy)
        self.stop_button.set_sensitive(self.busy and not self.stop_requested)

    def send(self, *_):
        if not self.send_button.get_sensitive():
            return
        value = self.entry.get_text().strip()
        if value:
            self.submit_callback(value)

    def set_choices(self, labels):
        self.choice_labels = tuple(labels)
        clear(self.choices)
        for label in self.choice_labels:
            def choose(control, selected=label):
                if control.is_sensitive() and control.is_ancestor(self.choices):
                    self.submit_callback(selected, from_choice=True)
            pill(self.choices, label, choose)
        self.choices.set_visible(bool(self.choice_labels))
        if self.explore:
            self.explore_group.set_visible(self.displayed is None or bool(self.choice_labels))
        else:
            self.choice_group.set_visible(bool(self.choice_labels))
            self.choice_heading.set_visible(bool(self.choice_labels))

    def request_reset(self, *_):
        self.reset_callback()

    def start(self, question=None, *, on_failure=None, status=None, from_choice=False, stop_immediately=False):
        """Accept a turn before any async staging, startup or bridge acknowledgement."""
        if self.busy or self.closed:
            return None
        self.active = Presentation(question, on_failure, from_choice, stop_immediately)
        if self.visual:
            self.visual.cancel_pending()
            self.visual.text_mode()  # keep a completed visual if this follow-up fails
        if self.answer_action is not None:
            self.answer_action.invalidate()
        self.stop_requested = False
        self.status.set_label(status or ('Pi is working…' if self.ready else 'Starting Pi…'))
        if self.stop_button:
            focus = self.window.get_focus()
            if focus and (focus.is_ancestor(self.composer_group) or focus.is_ancestor(self.choices)):
                self.stop_button.set_visible(True)
                self.stop_button.set_sensitive(True)
                self.stop_button.grab_focus()
        if question is not None and not from_choice:
            self.entry.set_text('')
        self.stack.set_visible_child_name('pi')
        self.update()
        return self.active

    def show_local(self, message, *, choices=(), from_choice=False):
        if not self.busy and not self.closed:
            if not from_choice:
                self.entry.set_text('')
            self._present(Presentation(None), self._answer_buffer(None, [(message, ())]), choices=choices)

    @staticmethod
    def _answer_buffer(question, spans):
        buf = Gtk.TextBuffer(enable_undo=False)
        tag_buffer(buf)
        if question:
            append(buf, [(question + '\n\n', ('strong',))])
        append(buf, spans)
        # Don't let the selection/caret track the last insertion at the bottom.
        buf.place_cursor(buf.get_start_iter())
        return buf

    def render(self, turn, answer, *, sources=(), status='', choices=(), on_ready=None, prepare_answer=None,
               unchecked_note='', picture_job=None, visual_model=None):
        if turn is not self.active:
            return
        self.status.set_label('Putting the answer together…' if self.explore else 'Finishing…')

        def prepare():
            markdown, labels = prepare_answer(answer) if prepare_answer else (answer, choices)
            tables = []
            spans = parts(markdown, tables=tables)
            if not any(line.strip() for line, _ in spans):
                raise ValueError('No readable answer')
            # Avoid blank paragraphs below the last readable line.
            # Never trim a tab or empty cell belonging to the final table.
            end = sum(len(line) for line, _ in spans)
            floor = tables[-1][1] if tables else 0
            while spans and end > floor:
                line, tags = spans[-1]
                keep = max(len(line.rstrip()), floor - (end - len(line)))
                if keep:
                    spans[-1] = (line[:keep], tags)
                    break
                end -= len(line)
                spans.pop()
            speech = self.answer_action.text_from_spans(spans) if self.answer_action is not None else ''
            return spans, labels, speech, tables

        def display(result, error):
            if turn is not self.active:
                return
            try:
                if error:
                    raise error
                spans, labels, speech, tables = result
                question = turn.question if self.answer_action is None else None
                buf = self._answer_buffer(question, spans)
            except Exception:
                self.fail(turn, 'render')
                return
            rows = sources() if callable(sources) else sources
            start_picture = picture_job(''.join(line for line, _ in spans)) if picture_job else None
            self._present(turn, buf, sources=rows, status=status, choices=labels, on_ready=on_ready,
                          note='' if rows else unchecked_note, start_picture=start_picture,
                          action_text=speech, show_question=bool(turn.question), visual_model=visual_model,
                          tables=tables, prefix=len(question) + 2 if question else 0)

        background(prepare, display)

    def present_context(self, turn, context, *, status, on_ready=None):
        """A structured result is the whole Answer, without model prose."""
        if turn is self.active:
            self._present(turn, self._answer_buffer(None, []), status=status, on_ready=on_ready, start_at=context)

    def _present(self, turn, buf, *, sources=(), status='', choices=(), on_ready=None, note='', start_picture=None,
                 start_at=None, action_text='', show_question=False, visual_model=None, tables=(), prefix=0):
        self.answer.set_buffer(buf)
        install_tables(self.answer, tables, prefix)
        self.answer.remove_css_class('dim-label')
        self.answer_area.set_visible(start_at is None)
        self.displayed, self.active = turn, None
        if self.answer_action is not None:
            header = [(turn.question, ('strong',))] if show_question else []
            self.question.set_buffer(self._answer_buffer(None, header))
            self.question_header.set_visible(show_question)
            self.answer_action.bind(turn, action_text if show_question else '')
        if self.visual:
            body = buf.get_text(*buf.get_bounds(), True) if visual_model else ''
            self.visual.bind(turn, model=visual_model, body=body)
        self.set_choices(choices)
        self.reference_popover.popdown()
        self.clear_picture(reserve=start_picture is not None)
        clear(self.reference_list)
        self.sources = sources
        for source in sources:
            self._reference(f"{source['title']}\n{source['url']}")
        self.references.set_visible(bool(sources))
        self.answer_note.set_label(note)
        self.answer_note.set_visible(bool(note))
        self.status.set_label(status)
        if on_ready:
            on_ready()
        self.stack.set_visible_child_name('answer')
        self.update()
        self._read_from_start(turn, self.card if start_at is None else start_at)
        if start_picture is not None:
            start_picture()

    def _read_from_start(self, turn, start_at):
        adjustment = self.answer_scroll.get_vadjustment()
        adjustment.set_value(0)
        self.read_position += 1
        position = self.read_position
        frames = 0
        # A new wrapped buffer can need another allocation before the reader
        # has a scroll range. Don't chase layouts or a reader who has moved.
        def after_layout():
            nonlocal frames
            if (position == self.read_position and turn is self.displayed and not self.busy
                    and self.stack.get_visible_child_name() == 'answer' and adjustment.get_value() == 0):
                ok, bounds = start_at.compute_bounds(self.reading)
                if ok:
                    target = bounds.get_y()
                    if frames < 4 and target > adjustment.get_upper() - adjustment.get_page_size():
                        frames += 1
                        self.reading.add_tick_callback(frame)
                    else:
                        adjustment.set_value(target)
            return False
        def frame(*_):
            GLib.idle_add(after_layout)
            return False
        self.reading.add_tick_callback(frame)

    def show_picture(self, turn, item, pixbuf, *, on_display=None):
        if (turn is None or turn is not self.displayed or self.busy or self.closed or pixbuf is None
                or self.picture_area.get_first_child() is not None):
            return False
        frame = Gtk.Overlay(overflow=Gtk.Overflow.HIDDEN)
        frame.add_css_class('conversation-photo')
        frame.set_child(Gtk.Box(width_request=PHOTO_SIZE, height_request=PHOTO_SIZE))
        pic = Gtk.Picture.new_for_pixbuf(pixbuf)
        pic.set_alternative_text(item['alt'])
        pic.set_content_fit(Gtk.ContentFit.CONTAIN if item.get('diagram') else Gtk.ContentFit.COVER)
        pic.set_can_shrink(True)
        frame.add_overlay(pic)
        frame.set_measure_overlay(pic, False)
        if on_display is not None:
            def mapped(widget):
                widget.disconnect(signal_id)
                on_display()
            signal_id = pic.connect('map', mapped)
        badge = Gtk.Image.new_from_icon_name('view-fullscreen-symbolic')
        badge.add_css_class('picture-enlarge-badge')
        badge.set_halign(Gtk.Align.END)
        badge.set_valign(Gtk.Align.END)
        frame.add_overlay(badge)
        enlarge = Gtk.Button(child=frame, tooltip_text='Enlarge picture')
        enlarge.add_css_class('picture-thumbnail')
        enlarge.update_property([Gtk.AccessibleProperty.LABEL], [f'Enlarge picture: {item["alt"]}'])
        enlarge.connect('clicked', lambda *_: self._enlarge_picture(item, pic.get_paintable(), pixbuf.get_width() / pixbuf.get_height()))
        self.picture_area.append(enlarge)
        self.picture_area.append(self._credit(item.get('caption', item['alt'])))
        self._picture_layout()
        if item.get('source'):
            credit = ' · '.join(item[key] for key in ('credit', 'license') if item.get(key))
            self.picture_reference = self._reference('\n'.join(filter(None, (f"Picture: {item.get('title', item['alt'])}",
                                                       credit, item.get('license_url'), item['source']))))
            self.references.set_visible(True)
        return True

    def _enlarge_picture(self, item, paintable, ratio):
        if self.picture_dialog is not None:
            return
        dialog = Adw.Dialog(title='Picture', content_width=840, content_height=620)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())  # Native Close button and dialog Escape handling.
        body = vbox(8)
        body.add_css_class('picture-viewer')
        picture = Gtk.Picture(paintable=paintable, alternative_text=item['alt'], content_fit=Gtk.ContentFit.CONTAIN)
        # Clip the image itself, not the surrounding letterbox, in either orientation.
        clip = Gtk.Box(overflow=Gtk.Overflow.HIDDEN)
        clip.add_css_class('conversation-photo')
        picture.set_hexpand(True)
        picture.set_vexpand(True)
        clip.append(picture)
        body.append(Gtk.AspectFrame(child=clip, ratio=ratio, obey_child=False, vexpand=True))
        body.append(self._credit(item.get('caption', item['alt'])))
        toolbar.set_content(body)
        dialog.set_child(toolbar)
        self.picture_dialog = dialog
        def closed(*_):
            if self.picture_dialog is dialog:
                self.picture_dialog = None
        dialog.connect('closed', closed)
        dialog.present(self.window)

    def _reference(self, value):
        label = text(value)
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_selectable(True)
        self.reference_list.append(label)
        return label

    def clear_picture(self, *, reserve=False):
        if self.picture_dialog is not None:
            self.picture_dialog.force_close()
            self.picture_dialog = None
        clear(self.picture_area)
        self.picture_area.set_halign(Gtk.Align.END)
        self.picture_reserved = reserve
        self._picture_layout()
        if self.picture_reference is not None:
            self.reference_list.remove(self.picture_reference)
            self.picture_reference = None
        self.references.set_visible(bool(self.sources))

    @staticmethod
    def _credit(value, style=None):
        label = text(value, style)
        # Credits wrap within the column rather than changing its width when a photo arrives.
        label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(1)
        return label

    def launch(self, presentation, role, model, age, prompt, tool, done, *, source=None, tools=None,
               thinking='off', authorize=None, unauthorized='Choose a Tutor model in Settings to ask questions.',
               plan_message=False, variant=None, workspace=None, first_version=None):
        if presentation is None or presentation is not self.active:
            return
        self.pending = (prompt, done, tool, authorize, unauthorized, plan_message)
        if self.ready:
            self._dispatch()
            return
        self.status.set_label('Starting Pi…')
        stamp = self.epoch
        def event(kind, turn, request, payload):
            GLib.idle_add(self._event, stamp, kind, turn, request, payload)
        def prepared(bridge, error):
            if stamp != self.epoch or presentation is not self.active:
                if bridge:
                    bridge.close()
                return
            if error:
                self._unavailable('Pi could not start. Check the selected model and installation.')
                return
            self.bridge = bridge
            self._terminal_start(stamp, bridge)
        options = {}
        if role in ('create-planner', 'create-worker'):
            options['remember_desktop'] = self.window.preferences.remember_create_desktop
        if first_version is not None:
            options['first_version'] = first_version
        background(lambda: Bridge(role, model, age, tool, event, source=source, tools=tools, thinking=thinking,
                                  **({'workspace': workspace} if workspace is not None else {}),
                                  **({'variant': variant} if variant else {}), **options), prepared)

    def _terminal_start(self, stamp, bridge):
        clear(self.terminal_area)
        terminal = SessionTerminal(interactive=bridge.role in ('create-planner', 'create-worker')
                                   and getattr(bridge, 'variant', None) is None)
        # Create's status row also holds Stop; leave it room at the minimum height.
        terminal.set_size(*((29, 5) if self.explore else (24, 3)))
        terminal.set_scroll_on_output(False)
        self.terminal_area.append(scrolled(terminal))  # VTE supplies the scrollback adjustment; GTK shows overflow only.
        manager = Adw.StyleManager.get_default()
        _apply_terminal_colors(terminal)
        manager.connect_object('notify::dark', _apply_terminal_colors, terminal)
        manager.connect_object('notify::high-contrast', _apply_terminal_colors, terminal)
        # Read-only VTE suppresses terminal color replies as well as keyboard input.
        bridge.env['COLORFGBG'] = '15;0' if manager.get_dark() else '0;15'
        self.terminal = terminal
        self.cancellable = Gio.Cancellable()
        def spawned(widget, pid, error, *_):
            if stamp != self.epoch:
                self._kill(pid)
                return
            if error or pid < 0:
                self._unavailable('Pi could not start. Check the local installation.')
                return
            self.pid = pid
        def exited(*_):
            if stamp != self.epoch:
                return
            self.pid = None
            # Let authenticated queued exit/status frames settle first if Pi closed its socket.
            def lost():
                if stamp == self.epoch and self.bridge:
                    self._unavailable('Pi exited before this request could finish.')
                return False
            GLib.timeout_add(250, lost)
        terminal.connect('child-exited', exited)
        try:
            terminal.spawn_async(Vte.PtyFlags.DEFAULT, str(bridge.cwd), bridge.argv,
                                 [f'{k}={v}' for k, v in bridge.env.items()], GLib.SpawnFlags(Vte.SPAWN_NO_PARENT_ENVV),
                                 None, None, 10000, self.cancellable, spawned, None)
        except (GLib.Error, TypeError):
            self._unavailable('This VTE installation could not start Pi.')

    @staticmethod
    def _kill(pid):
        if pid and pid > 0:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def make_visual(self, bridge, target, body, authorize, done):
        if (not self.ready or self.bridge is not bridge or self.current or self.pending
                or self.visual_request or not authorize()):
            return False
        turn, request = self.turn + 1, uuid4().hex
        try:
            bridge.submit_visual(turn, request, target, body, authorize=authorize)
        except (ValueError, Full):
            return False
        self.turn = turn
        self.visual_request = (turn, request, done)
        return True

    def stop_visual(self):
        if self.visual_request and self.bridge:
            try:
                self.bridge.stop(*self.visual_request[:2])
            except Full:
                self.close_run()

    def _dispatch(self):
        if not self.pending or self.visual_request:
            return
        prompt, done, tool, authorize, unauthorized, plan_message = self.pending
        self.pending = None
        if authorize is not None and not authorize():
            self.close_run()
            self.fail(self.active, 'unavailable', unauthorized)
            return
        self.turn += 1
        request = uuid4().hex
        self.current = (self.turn, request, self.active, done)
        if self.terminal:
            adjustment = self.terminal.get_vadjustment()
            adjustment.set_value(adjustment.get_upper())
        self.status.set_label('Pi is working…')
        try:
            self.bridge.submit(self.turn, request, prompt, tool, authorize=authorize, plan_message=plan_message)
        except ValueError as exc:
            self.close_run()
            self.fail(self.active, 'unavailable', str(exc))
        except Full:
            self.close_run()
            self.fail(self.active, 'rejected')

    def _event(self, stamp, kind, turn, request, payload):
        if self.epoch != stamp:
            return False
        if kind == 'ready':
            self.ready = True
            self._dispatch()
        elif kind == 'unavailable':
            self._unavailable(payload)
        elif self.visual_request and self.visual_request[:2] == (turn, request):
            if kind != 'busy':
                _, _, done = self.visual_request
                self.visual_request = None
                if kind == 'visual_skipped':
                    self.turn -= 1  # authorization changed before IPC; Pi never saw this number
                if kind in ('unknown', 'rejected'):
                    pending, self.pending = self.pending, None
                    self.close_run()
                    self.update()
                    if pending:
                        self.fail(self.active, 'unavailable')
                done(payload if kind == 'visual_completed' else None)
                if self.ready:
                    self._dispatch()
        elif self.current and self.current[:2] == (turn, request):
            if kind == 'busy':
                if not self.stop_requested:
                    self.status.set_label('Pi is working…')
            else:
                _, _, presentation, done = self.current
                self.current = None
                if self.stop_requested and kind == 'completed':
                    kind = 'aborted'
                    self.close_run()  # discard the late result and its unacknowledged context
                if kind in ('unknown', 'rejected'):
                    self.close_run()
                if kind == 'completed':
                    done(presentation, payload)
                else:
                    self.fail(presentation, kind)
        return False

    def _unavailable(self, message):
        in_flight = self.current or self.pending
        uncertain = self.current is not None
        self.close_run()
        self.update()
        # A settled answer can still render even if Pi disconnects afterwards.
        if in_flight:
            self.fail(self.active, 'unknown' if uncertain else 'unavailable', message)

    def fail(self, presentation, kind, detail=None):
        if presentation is None or presentation is not self.active:
            return
        notes = {'unknown': 'Delivery is uncertain. Nothing was retried. You can ask again yourself.',
                 'rejected': 'Pi did not accept this request. Check the model and try again.',
                 'aborted': 'Stopped. You can try again.',
                 'failed': 'Pi did not return a complete answer. You can try again.',
                 'render': 'The answer could not be displayed. You can try again.',
                 'unavailable': 'Pi is unavailable.'}
        self.active = None
        self.stop_requested = False
        if presentation.question is not None and not presentation.from_choice:
            self.entry.set_text(presentation.question)
        self.status.set_label((detail if kind != 'unknown' else None) or notes.get(kind, 'Something went wrong.'))
        if presentation.on_failure:
            presentation.on_failure(kind)
        self.stack.set_visible_child_name('answer')
        self.update()

    def stop(self, *_):
        if not self.busy or self.stop_requested:
            return
        if self.active.stop_immediately:
            self.close_run()
            self.fail(self.active, 'aborted')
        elif self.current and self.bridge:
            self.stop_requested = True
            try:
                self.bridge.stop(*self.current[:2])
            except Full:
                self.close_run()
                self.fail(self.active, 'unknown')
                return
            self.status.set_label('Stopping…')
            self.update()
        else:
            self.close_run()
            self.fail(self.active, 'aborted')

    def close_run(self):
        """Close just Pi, not a turn whose reply has already settled."""
        self.epoch += 1
        if self.cancellable:
            self.cancellable.cancel()
            self.cancellable = None
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        self._kill(self.pid)
        self.pid = self.pending = self.current = None
        self.ready = False
        self.turn = 0
        visual, self.visual_request = self.visual_request, None
        if visual:
            visual[2](None)

    def _invalidate(self):
        self.active = self.displayed = None
        if self.visual:
            self.visual.bind()
        if self.answer_action is not None:
            self.answer_action.bind(None, '')
            self.question.get_buffer().set_text('')
            self.question_header.set_visible(False)
        self.close_run()

    def close(self):
        self.closed = True
        self._invalidate()
        if self.visual:
            self.visual.close()
        self.update()

    def reset(self, *, focus=True):
        self._invalidate()
        self.show_terminal_placeholder()
        self.terminal = None
        self.entry.set_text('')
        self.empty_answer()
        self.stack.set_visible_child_name('answer')
        self.answer_scroll.get_vadjustment().set_value(0)
        self.status.set_label('')
        self.locked = self.stop_requested = False
        self.set_choices(())
        self.reference_popover.popdown()
        self.sources = ()
        self.clear_picture()
        clear(self.reference_list)
        self.update()
        if not self.explore and focus:
            self.entry.grab_focus()
