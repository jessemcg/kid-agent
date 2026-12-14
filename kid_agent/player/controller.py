"""Native player header, input ownership and GLib sources."""
from gi.repository import GLib, Gtk

from .evdev import NEUTRAL, discover
from .gamepad import Delivery


class Controller:
    def __init__(self, win, view, bar, standard):
        self.win, self.view = win, view
        self.delivery = Delivery(view, standard, GLib)
        self.pad = self.preferred = None
        self.watch = self.retry = self.focus_idle = 0
        self.loaded = self.closed = self.playing = False
        self.popover = Gtk.Popover()
        self.menu = Gtk.MenuButton(popover=self.popover)
        icons = Gtk.Box(spacing=3)
        icons.append(Gtk.Image.new_from_icon_name('input-gaming-symbolic'))
        self.badge = Gtk.Label()
        icons.append(self.badge)
        self.menu.set_child(icons)
        bar.pack_end(self.menu)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        def label(text=''):
            widget = Gtk.Label(label=text, wrap=True, max_width_chars=23, xalign=0)
            box.append(widget)
            return widget
        self.status = label()
        self.status.add_css_class('heading')
        self.help = label('Check the USB cable and the F310’s X switch, then reconnect.')
        self.buttons = label()
        self.levels = label()
        self.levels.add_css_class('numeric')
        label('This game uses its own controls.' if standard else
              'Start → Enter\nLeft stick or D-pad → arrows\nA or RT → Space')
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=box, width_request=224,
                                    propagate_natural_height=True, max_content_height=220)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.append(scroll)
        self.done = Gtk.Button(label='Done')
        self.done.connect('clicked', lambda *_: self.popover.popdown())
        content.append(self.done)
        self.popover.set_child(content)
        self.connection(False)
        self.popover.connect('notify::visible', self.checking)
        for obj, signal in ((win, 'notify::is-active'), (view, 'notify::has-focus'),
                            (view, 'map'), (view, 'unmap')):
            obj.connect(signal, self.refresh)
        win.connect('close-request', self.close)

    def connection(self, failed):
        badge, text = (('✓', 'Gamepad ready') if self.pad else
                       ('!', 'Can’t read gamepad') if failed else ('–', 'No gamepad found'))
        self.badge.set_label(badge)
        self.status.set_label(text)
        self.menu.set_tooltip_text(text)
        self.menu.update_property([Gtk.AccessibleProperty.LABEL], [text])
        self.help.set_visible(not self.pad)
        self.buttons.set_visible(bool(self.pad))
        self.levels.set_visible(bool(self.pad))
        self.show(self.pad.state() if self.pad else NEUTRAL)

    def show(self, state):
        x, y, rx, ry, *b = state
        names = 'A B X Y LB RB LT RT Back Start L3 R3 ↑ ↓ ← → Center'.split()
        pressed = [name for name, v in zip(names, b) if v >= .5]
        pressed.extend(s for s, v in zip(('↑', '↓', '←', '→'), (-y, y, -x, x)) if v >= .5 and s not in pressed)
        self.buttons.set_label('● ' + '  '.join(pressed) if pressed else 'Press a button')
        self.levels.set_label(f'Left   {x:+.0%}  {y:+.0%}\nRight   {rx:+.0%}  {ry:+.0%}\nLT {b[6]:.0%}   RT {b[7]:.0%}')

    def checking(self, *_):
        self.refresh()
        if self.popover.get_visible():
            self.done.grab_focus()
        elif not self.closed and not self.focus_idle:
            # GTK restores the menu button's focus after the hide notification.
            self.focus_idle = GLib.idle_add(self.restore_focus)

    def restore_focus(self):
        self.focus_idle = 0
        if not self.closed and not self.popover.get_visible() and self.win.is_active():
            self.view.grab_focus()
        return False

    def load(self, ready):
        self.loaded = ready
        if not ready:
            self.delivery.reset(unload=True)
        self.refresh()

    def refresh(self, *_):
        if self.closed:
            return
        active = self.win.is_active() and self.view.get_mapped()
        checking = self.popover.get_visible()
        play = active and self.loaded and self.view.has_focus() and not checking
        if self.playing != play:
            self.playing = play
            # Discard kernel reports queued for the previous consumer. Reopen
            # the same device with a fresh state snapshot before rearming.
            self.detach()
        if not active or not (checking or play):
            self.detach()
        elif not self.pad and not self.retry:
            self.connect_pad()
        elif checking and self.pad:
            self.show(self.pad.state())

    def connect_pad(self):
        self.retry = 0
        self.pad, failed = discover(preferred=self.preferred)
        self.connection(failed)
        if self.pad:
            self.preferred = self.pad.identity
            flags = GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL
            self.watch = GLib.io_add_watch(self.pad.fd, GLib.PRIORITY_DEFAULT, flags, self.read)
            if self.playing:
                self.delivery.input(self.pad.state())
        else:
            self.retry = GLib.timeout_add(1000, self.connect_pad)
        return False

    def read(self, fd, condition):
        try:
            if condition & (GLib.IO_HUP | GLib.IO_ERR | GLib.IO_NVAL):
                raise OSError('disconnected')
            for state in self.pad.frames():
                if state is None:
                    self.delivery.reset()
                    self.show(NEUTRAL)
                elif self.playing:
                    self.delivery.input(state)
                elif self.popover.get_visible():
                    self.show(state)
        except BlockingIOError:
            pass
        except (OSError, ValueError) as error:
            self.watch = 0
            self.preferred = None
            self.detach()
            self.connection(isinstance(error, (ValueError, PermissionError)))
            self.retry = GLib.timeout_add(1000, self.connect_pad)
            return False
        return True

    def detach(self):
        for source in (self.watch, self.retry):
            if source:
                GLib.source_remove(source)
        self.watch = self.retry = 0
        if self.pad:
            self.pad.close()
            self.pad = None
            self.delivery.reset()

    def close(self, *_):
        self.closed = True
        if self.focus_idle:
            GLib.source_remove(self.focus_idle)
            self.focus_idle = 0
        self.delivery.close()
        self.detach()
        return False
