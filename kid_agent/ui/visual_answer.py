"""A Learn answer's alternate, display-only presentation and GTK local controls."""
from dataclasses import dataclass
from queue import Full
from threading import Thread

from gi.repository import Adw, Gdk, GLib, Gtk, Pango, Vte

from ..agent.limits import VISUAL_BODY_LIMIT, visual_text
from ..learn.visual import VisualJob
from .common import button, clear, text, vbox

VISUAL_ICON = 'kid-agent-visual-answer-symbolic'
TEXT_ICON = 'kid-agent-text-answer-symbolic'

# Contrast-checked against the answer card in each appearance. The terminal
# receives only these app-owned SGR codes, never ANSI from the worker.
_LIGHT = ('#20242c', ('#2258a3', '#136640', '#835200', '#a82e36', '#75428a', '#00636e', '#643c98', '#794c19'), '#505861')
_DARK = ('#f2f4f8', ('#8fbaff', '#81d7ab', '#f2c16d', '#ff9faa', '#dfaff3', '#81d5de', '#c8b2ff', '#fac389'), '#b9c1cd')


def rgba(hex_color):
    value = Gdk.RGBA()
    value.parse(hex_color)
    return value


def sgr(style, colors, muted):
    options = ['0']
    for token in style:
        effect = {'B': '1', 'I': '3', 'U': '4', 'S': '9'}.get(token)
        if effect:
            options.append(effect)
        else:
            bg = token in 'JKLMNOPQ'
            color = (muted if token == 'm' else colors['agwr'.index(token)] if token in 'agwr'
                     else colors['JKLMNOPQ'.index(token)] if bg else colors[int(token)])
            options.extend(['48' if bg else '38', '2', *(str(int(color[i:i+2], 16)) for i in (1, 3, 5))])
    return '\x1b[' + ';'.join(options) + 'm'


@dataclass(eq=False, frozen=True)
class Answer:
    presentation: object
    model: str
    body: str
    bridge: object
    tutor_turn: int


class VisualAnswer:
    def __init__(self, conv):
        self.conv = conv
        self.answer = self.job = self.running = self.frame = None
        self.mode = self.waiting = self.retry = self.cancel_focus = False
        self.painted = None
        self.paint_source = self.paint_tries = 0
        self.controls = {}
        self.action = Gtk.Button(icon_name=VISUAL_ICON, css_classes=['flat'], visible=False)
        self.action.connect('clicked', self._tap)
        self.feedback = text('', 'caption')
        self.feedback.set_hexpand(True)
        self.feedback.set_accessible_role(Gtk.AccessibleRole.STATUS)
        self.feedback.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.cancel = button('Cancel', lambda *_: self.cancel_pending(focus=True))
        self.cancel.set_visible(False)
        self.spinner = Gtk.Spinner(valign=Gtk.Align.CENTER, visible=False)
        self.notice = Gtk.Box(spacing=6, visible=False)
        self.notice.append(self.spinner)
        self.notice.append(self.feedback)
        self.notice.append(self.cancel)

        self.widget = vbox(0)
        self.widget.set_visible(False)
        self.view = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                       vscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True)
        self.widget.append(self.view)
        self.terminal = Vte.Terminal(input_enabled=False, allow_hyperlink=False, scrollback_lines=0,
                                     css_classes=['visual-terminal'], focusable=False, can_target=False,
                                     halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.terminal.set_size(20, 1)
        self.terminal.set_cursor_blink_mode(Vte.CursorBlinkMode.OFF)
        self.terminal.set_scroll_on_output(False)
        self.terminal.update_property([Gtk.AccessibleProperty.LABEL, Gtk.AccessibleProperty.DESCRIPTION],
                                      ['Visual answer', 'Use the named controls to explore. Escape returns to the original text.'])
        # Fixed hit rects do not set the terminal measurement or intercept VTE input.
        self.canvas = Gtk.Overlay(child=self.terminal, halign=Gtk.Align.START)
        self.targets = Gtk.Fixed()
        self.canvas.add_overlay(self.targets)
        self.canvas.set_measure_overlay(self.targets, False)
        self.view.set_child(Gtk.Viewport(child=self.canvas, scroll_to_focus=True))
        self.view.get_hadjustment().connect('changed', lambda *_: self._queue_paint())
        self.terminal.connect('char-size-changed', lambda *_: self._queue_paint())
        self.widget.connect('map', lambda *_: self._queue_paint())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._escape)
        conv.widget.add_controller(keys)
        settings = Gtk.Settings.get_default()
        self._font()
        manager = Adw.StyleManager.get_default()
        self.watchers = [(settings, settings.connect('notify::gtk-font-name', lambda *_: self._font())),
                         (manager, manager.connect('notify::dark', lambda *_: self._colors())),
                         (manager, manager.connect('notify::high-contrast', lambda *_: self._colors()))]
        self._colors()

    def close(self):
        for obj, handler in self.watchers:
            obj.disconnect(handler)
        self.watchers.clear()

    def _font(self):
        font = Pango.FontDescription.from_string(Gtk.Settings.get_default().get_property('gtk-font-name'))
        font.set_family('monospace')
        self.terminal.set_font(font)
        self.painted = None
        self._queue_paint()

    def _colors(self):
        self.colors = _DARK if Adw.StyleManager.get_default().get_dark() else _LIGHT
        # Let GTK paint the card behind the visual instead of duplicating its
        # background color. Explicit chart cell styles still paint normally.
        self.terminal.set_colors(rgba(self.colors[0]), rgba('#0000'), [])
        self.painted = None
        self._queue_paint()

    def bind(self, presentation=None, *, model=None, body=''):
        self.invalidate()
        bridge = self.conv.bridge
        if (presentation is not None and presentation.question and model and bridge and bridge.model == model
                and bridge.visual_snapshot and visual_text(body, VISUAL_BODY_LIMIT)):
            self.answer = Answer(presentation, model, body, bridge, self.conv.turn)
        else:
            self.answer = None

    def _can_generate(self):
        return bool(self.answer and self.conv.ready and self.conv.bridge is self.answer.bridge)

    def eligible(self, answer):
        prefs = self.conv.window.preferences
        return (answer is not None and self.answer is answer and self.conv.displayed is answer.presentation
                and not self.conv.closed and prefs.tutor == answer.model and prefs.authorized(answer.model))

    def preferences_changed(self):
        if not self.eligible(self.answer):
            self.invalidate()
        self.update()

    def _answer_visible(self):
        return self.conv.stack.get_visible_child_name() == 'answer' and self.conv.widget.get_mapped()

    def update(self):
        pending = self.job is not None and self.frame is None
        visible = (self.eligible(self.answer) and not (self.conv.busy or self.conv.locked)
                   and (self._can_generate() or self.job is not None))
        self.action.set_visible(visible and not pending)
        working = visible and pending
        self.cancel.set_visible(working)
        self.spinner.set_visible(working)
        self.spinner.set_spinning(working)
        if self.mode:
            icon, name = TEXT_ICON, 'Show text'
        else:
            icon = VISUAL_ICON
            name = 'Show visual' if self.frame else 'Try visual again' if self.retry else 'Make a visual'
        if self.action.get_icon_name() != icon:
            self.action.set_icon_name(icon)
        if self.action.get_tooltip_text() != name:
            self.action.set_tooltip_text(name)
            self.action.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self.action.set_sensitive(bool(self.job or not self.running))

    def _message(self, value=''):
        self.feedback.set_label(value)
        self.notice.set_visible(bool(value))

    def _tap(self, *_):
        if not self.action.get_mapped() or not self._answer_visible() or self.conv.busy or self.conv.locked:
            return
        if self.mode:
            self.text_mode(focus=True)
        elif self.frame:
            self._show_visual()
        elif self._can_generate() and self.job is None and self.running is None and self.eligible(self.answer):
            answer = self.answer
            self._message('Making your visual…')
            job = self.job = self.running = VisualJob(answer.body, self._width(), lambda: self.eligible(answer),
                                                        self._post, answer.bridge.visual_snapshot, answer.bridge.visual_node)
            self.update()
            self.cancel.grab_focus()
            if not self.conv.make_visual(answer.bridge, answer.tutor_turn, answer.body, job.allowed,
                                         lambda artifact: self._settled(job, artifact)):
                self._settled(job, None)

    def _settled(self, job, artifact):
        if job is not self.job or not job.allowed() or artifact is None:
            self._result(job, None)
            self._reaped(job)
            return

        def run():
            try:
                job.run(artifact)
            finally:
                GLib.idle_add(self._reaped, job)

        # Closing sets cancel; let this thread reap the offline viewer.
        Thread(target=run, name='kid-visual').start()

    def _post(self, job, frame):
        GLib.idle_add(self._result, job, frame, True)

    def _reaped(self, job):
        if self.running is job:
            self.running = None
            self.update()
            if self.cancel_focus and self._answer_visible() and self.action.get_visible():
                self.action.grab_focus()
            self.cancel_focus = False
        return False

    def _result(self, job, frame, from_viewer=False):
        if job is not self.job or job.cancel.is_set() or not self.eligible(self.answer):
            return False
        first = self.frame is None
        self.waiting = False
        if frame is None:
            focus = self._answer_visible()
            self.invalidate()
            self.retry = True
            self.cancel_focus = focus
            self._message(('Could not open this visual in the local viewer.' if from_viewer else
                           'Could not make this visual.') if first else 'The visual stopped.')
            self.update()
        elif first and (not self._answer_visible() or self.conv.busy or self.conv.locked):
            self.cancel_pending()
        else:
            self.frame = frame
            if first:
                self._show_visual()
            self._queue_paint()
        return False

    def _show_visual(self):
        self._message()
        self.mode = True
        self.widget.set_visible(True)
        self.conv.answer.set_visible(False)
        self.conv._picture_layout()
        self.conv.update()
        self.action.grab_focus()
        self.conv._read_from_start(self.conv.displayed, self.conv.card)

    def text_mode(self, *, focus=False):
        if not self.mode:
            return
        self.mode = False
        self._stop_paint()
        self.widget.set_visible(False)
        self.conv.answer.set_visible(True)
        self.conv._picture_layout()
        self.conv.update()
        if focus:
            self.action.grab_focus()
            self.conv._read_from_start(self.conv.displayed, self.conv.card)

    def _escape(self, _controller, key, *_):
        if key == Gdk.KEY_Escape and self.mode and self._answer_visible():
            self.text_mode(focus=True)
            return True
        return False

    def cancel_pending(self, *, focus=False):
        if self.job and self.frame is None:
            self.invalidate()
            self.cancel_focus = focus

    def invalidate(self):
        self.cancel_focus = self.retry = False
        if self.job:
            self.job.cancel.set()
            if self.frame is None:
                self.conv.stop_visual()
        self.job = self.frame = self.painted = None
        self.waiting = False
        clear(self.targets)
        self.controls.clear()
        self.terminal.reset(True, True)
        self._message()
        self.text_mode()
        self.update()

    def _width(self):
        width = (self.view.get_width() if self.mode and self.view.get_width() > 1 else
                 self.conv.answer_area.get_width() - 20)
        return min(120, max(20, width // max(1, self.terminal.get_char_width())))

    def _queue_paint(self):
        if self.mode and self.widget.get_mapped() and not self.paint_source:
            self.paint_tries = 0
            self.paint_source = GLib.timeout_add(16, self._draw)

    def _stop_paint(self):
        if self.paint_source:
            GLib.source_remove(self.paint_source)
            self.paint_source = 0

    def _draw(self):
        frame = self.frame
        if self.mode and frame is not None and self.widget.get_mapped():
            cw, ch = self.terminal.get_char_width(), self.terminal.get_char_height()
            key = (frame.serial, cw, ch, self.colors)
            if key != self.painted:
                if cw > 0 and ch > 0:
                    self._paint(frame, cw, ch, key)
                if key != self.painted:
                    self.paint_tries += 1
                    if self.paint_tries < 60:
                        return True  # give GTK time to allocate the resized grid
                    self.paint_source = 0
                    return self._result(self.job, None)
            if frame.width != (width := self._width()) and not self.waiting:
                self._command('resize', width=width)
        self.paint_source = 0
        return False

    def _command(self, command, **args):
        if self.mode and self.job and not self.waiting:
            self.waiting = True
            try:
                self.job.commands.put_nowait((command, args))
            except Full:
                self._result(self.job, None)

    def _activate(self, frame, target, key=None):
        if self.frame is frame and self.mode and self._answer_visible():
            self._command('activate', **{'from': frame.serial, 'target': target.id, 'key': key})

    def _paint(self, frame, cw, ch, key):
        term = self.terminal
        if term.get_size_request() != (frame.width * cw, len(frame.rows) * ch):
            term.set_size(frame.width, len(frame.rows))
            term.set_size_request(frame.width * cw, len(frame.rows) * ch)
            return
        # Don't feed before GTK lays out the new terminal grid, or VTE can
        # truncate an entire first frame when a hidden column becomes visible.
        if term.get_column_count() < frame.width or term.get_row_count() < len(frame.rows):
            return
        self.painted = key
        colors, muted = self.colors[1:]
        term.reset(True, True)
        screen = ['\x1b[?25l\x1b[?7l']  # hide cursor; don't wrap at the rightmost cell
        styles = {}
        for i, row in enumerate(frame.rows, 1):
            screen.append(f'\x1b[{i};1H')
            for style, run in row:
                if style not in styles:
                    styles[style] = sgr(style, colors, muted)
                screen.extend((styles[style], run))
        term.feed(''.join(screen).encode())
        focus = self.conv.window.get_focus()
        keep = next((k for k, w in self.controls.items() if w is focus), None)
        clear(self.targets)
        self.controls.clear()
        for hit in frame.hits:
            role = Gtk.AccessibleRole.TAB if hit.kind == 'tab' else Gtk.AccessibleRole.BUTTON
            control = Gtk.Button(css_classes=['visual-hit'], cursor=Gdk.Cursor.new_from_name('pointer'),
                                 accessible_role=role, width_request=hit.w * cw, height_request=hit.h * ch)
            label = f'{hit.label} details' if hit.kind == 'tip' else hit.label
            control.update_property([Gtk.AccessibleProperty.LABEL], [label])
            if hit.kind == 'tab':
                control.update_state([Gtk.AccessibleState.SELECTED], [int(hit.active)])
            elif hit.kind in ('faq', 'tip'):
                control.update_state([Gtk.AccessibleState.EXPANDED], [int(hit.active)])
            control.connect('clicked', lambda _, t=hit: self._activate(frame, t))
            if hit.kind == 'pan':
                keys = Gtk.EventControllerKey()
                keys.connect('key-pressed', self._pan_key, frame, hit)
                control.add_controller(keys)
            self.targets.put(control, hit.x * cw, hit.y * ch)
            self.controls[hit.id] = control
        if keep in self.controls:
            self.controls[keep].grab_focus()
        elif keep is not None:
            self.action.grab_focus()

    def _pan_key(self, _controller, key, _code, _state, frame, hit):
        if key in (Gdk.KEY_Left, Gdk.KEY_Right):
            self._activate(frame, hit, 'left' if key == Gdk.KEY_Left else 'right')
            return True
        return False
