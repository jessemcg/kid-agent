"""Shared Learn/Create conversation, a read-only VTE, and turn ownership."""
import os
import signal
from uuid import uuid4

from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Vte

from ..agent.bridge import Bridge
from .common import ask, background, button, clear, flow_add, scrolled, text, vbox
from .markdown import append, tag_buffer


class Conversation:
    def __init__(self, window, submit, reset, *, initial, followup, reset_label):
        self.window, self.submit_callback, self.reset_callback = window, submit, reset
        self.initial, self.followup = initial, followup
        self.widget = vbox(9)
        self.widget.set_vexpand(False)
        self.stack = Gtk.Stack(vexpand=False, hhomogeneous=False, vhomogeneous=False)
        self.tabs = Gtk.StackSwitcher(stack=self.stack, halign=Gtk.Align.START)
        self.widget.append(self.tabs)
        self.widget.append(self.stack)
        self.answer = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                   left_margin=8, right_margin=8, top_margin=8, bottom_margin=8,
                                   pixels_below_lines=3, vexpand=True, hexpand=True)
        self.answer.add_css_class('conversation-text')
        tag_buffer(self.answer.get_buffer())
        self.answer_scroll = scrolled(self.answer)
        self.answer_scroll.set_min_content_height(92)
        self.answer_scroll.set_propagate_natural_height(True)
        self.answer_scroll.set_max_content_height(350)
        self.answer_area = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.answer_area.append(self.answer_scroll)
        self.picture_area = vbox(6)
        self.answer_area.append(self.picture_area)
        self.stack.add_titled(self.answer_area, 'answer', 'Answer')
        self.terminal_area = vbox()
        self.stack.add_titled(self.terminal_area, 'pi', 'Pi session')
        self.status = text('', 'caption')
        self.status.update_property([Gtk.AccessibleProperty.LABEL], ['Conversation status'])
        self.widget.append(self.status)
        self.choices = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=5, max_children_per_line=3)
        self.widget.append(self.choices)
        self.entry = Gtk.Entry(placeholder_text='Write here…', max_length=6000, hexpand=True)
        self.entry.update_property([Gtk.AccessibleProperty.LABEL], ['Your message'])
        self.entry.connect('activate', self.send)
        self.widget.append(self.entry)
        self.buttons = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=5, max_children_per_line=3)
        self.widget.append(self.buttons)
        self.send_button = button(initial, self.send, suggest=True)
        self.stop_button = button('Stop', self.stop)
        self.reset_button = button(reset_label, self.request_reset)
        for item in (self.send_button, self.stop_button, self.reset_button):
            flow_add(self.buttons, item)
        self.terminal = None
        self.bridge = None
        self.pid = None
        self.cancellable = None
        self.epoch = 0
        self.turn = 0
        self.current = None
        self.ready = False
        self.pending = None
        self.stop_requested = False
        self.last_submitted = ''
        self.has_answer = False
        self.locked = False
        self.allow_new = True
        self.show_terminal_placeholder()
        self.empty_answer()
        self.set_choices(())
        self.set_picture(missing=False)
        self.update()

    def empty_answer(self):
        self.answer.get_buffer().set_text('Your conversation will appear here.')
        self.answer.add_css_class('dim-label')

    def show_terminal_placeholder(self):
        clear(self.terminal_area)
        desc = text('When you ask or make something, you can watch Pi work here. This is a read-only view.', 'dim-label')
        desc.set_margin_top(12)
        self.terminal_area.append(desc)

    def narrow(self, value):
        self.answer_area.set_orientation(Gtk.Orientation.VERTICAL if value else Gtk.Orientation.HORIZONTAL)
        self.picture_area.set_size_request(-1 if value else 215, -1)

    def update(self):
        busy = self.current is not None or self.pending is not None
        self.send_button.set_label(self.followup if self.has_answer else self.initial)
        self.entry.set_sensitive(not busy and not self.locked)
        self.send_button.set_sensitive(not busy and not self.locked)
        self.stop_button.set_sensitive(busy)
        self.reset_button.set_sensitive(self.allow_new)

    def send(self, *_):
        if not self.send_button.get_sensitive():
            return
        value = self.entry.get_text().strip()
        if value:
            self.submit_callback(value)

    def set_choices(self, labels):
        while child := self.choices.get_first_child():
            self.choices.remove(child)
        for label in labels:
            def choose(_, selected=label):
                self.entry.set_text(selected)
                self.send()
            flow_add(self.choices, button(label, choose))
        self.choices.set_visible(bool(labels))

    def request_reset(self, *_):
        if self.entry.get_text() or self.current or self.pending or self.has_answer or self.last_submitted:
            ask(self.window, 'Start fresh?', 'The current conversation, draft and any unfinished work will be cleared.',
                'Start fresh', self.reset_callback)
        else:
            self.reset_callback()

    def add(self, question, answer_spans):
        buf = self.answer.get_buffer()
        if not self.has_answer:
            buf.set_text('')
            self.answer.remove_css_class('dim-label')
        if question:
            append(buf, [(question + '\n\n', ('strong',))])
        append(buf, answer_spans)
        self.has_answer = True
        mark = buf.create_mark(None, buf.get_end_iter(), False)
        GLib.idle_add(self._scroll, buf, mark)

    def _scroll(self, buf, mark):
        if self.stack.get_visible_child_name() == 'answer':
            self.answer.scroll_to_mark(mark, 0.03, False, 0, 0)
        buf.delete_mark(mark)
        return False

    def set_picture(self, item=None, pixbuf=None, missing=True):
        clear(self.picture_area)
        self.picture_area.set_visible(item is not None or missing)
        if item and pixbuf:
            pic = Gtk.Picture.new_for_pixbuf(pixbuf)
            pic.set_alternative_text(item['alt'])
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_can_shrink(True)
            pic.set_size_request(186, 118)
            spacer = Adw.Clamp(maximum_size=235, child=pic)
            self.picture_area.append(spacer)
            self.picture_area.append(text(item['alt']))
            self.picture_area.append(text(f"{item['credit']} · {item['license']}", 'caption'))
            source = text(item['source'], 'caption')
            source.set_selectable(True)
            self.picture_area.append(source)
        elif missing:
            self.picture_area.append(text('No suitable picture found', 'dim-label'))

    def begin(self, role, model, age, prompt, tool, done, *, question=None, echo=True, source=None, thinking='off'):
        if self.current or self.pending:
            return
        self.last_submitted = question or prompt
        if echo:
            self.entry.set_text('')
            self.set_choices(())
        self.pending = (prompt, done, question, tool)
        self.update()
        self.status.set_label('Starting Pi…' if not self.ready else 'Sending…')
        if self.ready:
            self._dispatch()
            return
        stamp = self.epoch
        def event(kind, turn, request, payload):
            GLib.idle_add(self._event, stamp, kind, turn, request, payload)
        def prepared(bridge, error):
            if stamp != self.epoch:
                if bridge:
                    bridge.close()
                return
            if error:
                self._unavailable('Pi could not start. Check the selected model and installation.')
                return
            self.bridge = bridge
            self._terminal_start(stamp, bridge)
        background(lambda: Bridge(role, model, age, tool, event, source=source, thinking=thinking), prepared)

    def _terminal_start(self, stamp, bridge):
        clear(self.terminal_area)
        terminal = Vte.Terminal(hexpand=True, vexpand=True, input_enabled=False, focusable=False, scrollback_lines=2500)
        terminal.set_size(35, 8)
        terminal.set_scroll_on_output(False)
        terminal.update_property([Gtk.AccessibleProperty.LABEL], ['Read-only Pi terminal'])
        # No hyperlinks, context menu, drag/drop, paste shortcuts, or PTY input.
        terminal.set_allow_hyperlink(False)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', lambda *_: True)
        terminal.add_controller(keys)
        shell = Gtk.Box()
        shell.append(terminal)
        shell.append(Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL, adjustment=terminal.get_vadjustment()))
        self.terminal_area.append(shell)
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

    def _dispatch(self):
        if not self.pending:
            return
        prompt, done, question, tool = self.pending
        self.pending = None
        self.turn += 1
        request = uuid4().hex
        self.current = (self.turn, request, done, question)
        self.stop_requested = False
        self.bridge.submit(self.turn, request, prompt, tool)
        self.update()

    def _event(self, stamp, kind, turn, request, payload):
        if self.epoch != stamp:
            return False
        if kind == 'ready':
            self.ready = True
            self._dispatch()
        elif kind == 'unavailable':
            self._unavailable(payload)
        elif self.current and self.current[:2] == (turn, request):
            if kind == 'busy':
                self.status.set_label('Pi is working…')
            else:
                _, _, done, question = self.current
                self.current = None
                if self.stop_requested and kind == 'completed':
                    kind, payload = 'aborted', None
                    self.close_run()  # discard the late result and its unacknowledged context
                if kind in ('unknown', 'rejected'):
                    self.close_run()
                self.update()
                done(kind, payload, question, self.epoch)
        return False

    def _unavailable(self, message):
        callback, question = (self.current[2:] if self.current else self.pending[1:3] if self.pending else (None, None))
        uncertain = self.current is not None
        self.close_run()
        self.update()
        if callback:
            callback('unknown' if uncertain else 'unavailable', message, question, self.epoch)
        else:
            self.status.set_label(message)

    def stop(self, *_):
        if self.current and self.bridge and not self.stop_requested:
            self.stop_requested = True
            self.bridge.stop(*self.current[:2])
            self.stop_button.set_sensitive(False)
            self.status.set_label('Stopping…')
        elif self.pending:
            _, done, question, _ = self.pending
            self.close_run()
            self.update()
            done('aborted', None, question, self.epoch)

    def close_run(self):
        self.epoch += 1
        if self.cancellable:
            self.cancellable.cancel()
            self.cancellable = None
        if self.bridge:
            self.bridge.close()
            self.bridge = None
        self._kill(self.pid)
        self.pid = None
        self.pending = self.current = None
        self.ready = False
        self.turn = 0

    def reset(self):
        self.close_run()
        self.show_terminal_placeholder()
        self.terminal = None
        self.entry.set_text('')
        self.empty_answer()
        self.stack.set_visible_child_name('answer')
        self.status.set_label('')
        self.last_submitted = ''
        self.has_answer = self.locked = False
        self.set_choices(())
        self.set_picture(missing=False)
        self.update()
        self.entry.grab_focus()


def turn_failure(conv, kind, question, detail=None):
    notes = {'unknown': 'Delivery is uncertain. Nothing was retried. You can ask again yourself.',
             'rejected': 'Pi did not accept this request. Check the model and try again.',
             'aborted': 'Stopped. You can try again.', 'failed': 'Pi did not return a complete answer. You can try again.',
             'unavailable': detail or 'Pi is unavailable.'}
    conv.status.set_label(notes.get(kind, 'Something went wrong.'))
    if question:
        conv.entry.set_text(question[:6000])
