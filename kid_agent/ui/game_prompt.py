"""The native, bounded paragraph editor shared by Create's two composers."""
from gi.repository import Gdk, GLib, Gtk


class PromptBuffer(Gtk.TextBuffer):
    def do_insert_text(self, pos, text, length):
        # GTK already removed any replaced selection. Limit just the insertion,
        # not the whole buffer: a paste in the middle must keep the suffix.
        room = 6000 - self.get_char_count()
        if not room:
            return
        if 0 <= length < len(raw := text.encode('utf-8')):
            text = raw[:length].decode('utf-8')
        text = text.replace('\r\n', '\n').replace('\r', '\n')[:room]
        if text:
            Gtk.TextBuffer.do_insert_text(self, pos, text, len(text.encode('utf-8')))


class PromptBox(Gtk.Box):
    """Keep keyboard order independent of where the action buttons are placed."""
    def __init__(self, editor, actions, **kwargs):
        super().__init__(spacing=6, **kwargs)
        self.editor, self.actions = editor, actions
        self.append(editor.scroller)
        self.append(actions)

    def do_focus(self, direction):
        if direction not in (Gtk.DirectionType.TAB_FORWARD, Gtk.DirectionType.TAB_BACKWARD):
            return Gtk.Box.do_focus(self, direction)
        root = self.get_root()
        focus = root.get_focus() if root else None
        controls = [self.editor, *self.actions]
        if direction == Gtk.DirectionType.TAB_BACKWARD:
            controls.reverse()
        if focus in controls:
            controls = controls[controls.index(focus) + 1:]
        return any(control.get_mapped() and control.grab_focus() for control in controls)


class GamePrompt(Gtk.TextView):
    def __init__(self, label, send_label, send, *, height_limit=None):
        super().__init__(buffer=PromptBuffer(enable_undo=True), accepts_tab=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                         top_margin=6, bottom_margin=6, left_margin=8, right_margin=8)
        self.scroller = Gtk.ScrolledWindow(child=self, hexpand=True, has_frame=True, overlay_scrolling=False,
                                           focusable=False,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER, valign=Gtk.Align.START,
                                           css_classes=['game-prompt'])
        self.height_limit = height_limit  # Optional outer Answer viewport adjustment, in pixels.
        self._watched = []
        self._resize_idle = 0
        self.connect('map', self._map)
        self.connect('unmap', self._unmap)
        self.update_property([Gtk.AccessibleProperty.LABEL], [label])
        self.describe_shortcut(send_label)

        def key_pressed(_controller, key, _code, state):
            if (key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                    and state & Gtk.accelerator_get_default_mod_mask() == Gdk.ModifierType.CONTROL_MASK):
                send()
                return True
            return False

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', key_pressed)
        self.add_controller(keys)

    def describe_shortcut(self, send_label):
        hint = f'Enter starts a new line. Ctrl+Enter: {send_label}.'
        if hint != self.get_tooltip_text():
            self.set_tooltip_text(hint)
            self.update_property([Gtk.AccessibleProperty.DESCRIPTION], [hint])

    def get_text(self):
        buffer = self.get_buffer()
        return buffer.get_text(*buffer.get_bounds(), True)

    def set_text(self, text):
        self.get_buffer().set_text(text)

    def _map(self, *_):
        settings = self.get_settings()
        watches = [(settings, 'gtk-font-name'), (settings, 'gtk-xft-dpi')]
        if self.height_limit is not None:
            watches.append((self.height_limit, 'page-size'))
        self._watched = [(obj, obj.connect(f'notify::{prop}', self._queue_height)) for obj, prop in watches]
        self._queue_height()

    def _unmap(self, *_):
        for obj, signal in self._watched:
            obj.disconnect(signal)
        self._watched.clear()
        if self._resize_idle:
            GLib.source_remove(self._resize_idle)
            self._resize_idle = 0

    def _queue_height(self, *_):
        # The outer adjustment can change during allocation. Resize after GTK
        # has finished the layout, and never measure the draft itself.
        if not self._resize_idle:
            self._resize_idle = GLib.idle_add(self._update_height)

    def _update_height(self):
        self._resize_idle = 0
        _, height = self.create_pango_layout('\n'.join(['Mg'] * 5)).get_pixel_size()
        # Allow for pixel rounding between Pango's full layout and GTK's
        # per-line layout. The scroller's CSS adds its 1px frame on each side.
        height += self.get_top_margin() + self.get_bottom_margin() + 2
        if self.height_limit is not None and self.height_limit.get_page_size() > 0:
            height = min(height, max(1, int(self.height_limit.get_page_size()) - 2))
        self.scroller.set_min_content_height(height)
        return GLib.SOURCE_REMOVE
