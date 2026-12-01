from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gio, GLib, Gtk

EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix='kid-io')


def background(function, done):
    def complete(future):
        try:
            value = future.result()
        except Exception as exc:
            GLib.idle_add(done, None, exc)
        else:
            GLib.idle_add(done, value, None)
    EXECUTOR.submit(function).add_done_callback(complete)


def button(label, action, *, suggest=False):
    b = Gtk.Button(label=label)
    caption = b.get_child()
    caption.set_wrap(True)
    caption.set_max_width_chars(34)
    if suggest:
        b.add_css_class('suggested-action')
    b.connect('clicked', action)
    return b


def flow_add(flow, widget):
    # A wrapping row of actions should tab to the button, not a grid cell
    # with no selection/activation semantics of its own.
    flow.append(Gtk.FlowBoxChild(child=widget, focusable=False))


def text(value='', style=None):
    label = Gtk.Label(label=value, xalign=0, wrap=True, selectable=False)
    if style:
        label.add_css_class(style)
    return label


def icon(name, size):
    image = Gtk.Image.new_from_icon_name(name)
    image.set_pixel_size(size)
    return image


def vbox(spacing=12):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def scrolled(child):
    return Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)


def section(child):
    child.set_margin_top(22)
    child.set_margin_bottom(22)
    child.set_margin_start(18)
    child.set_margin_end(18)
    clamp = Adw.Clamp(maximum_size=880, tightening_threshold=670, child=child)
    return scrolled(clamp)


def conversation_layout(child):
    """Clamp a conversation without putting its composer in a scroller."""
    child.set_margin_start(14)
    child.set_margin_end(14)
    child.set_margin_top(8)
    child.set_margin_bottom(8)
    return Adw.Clamp(maximum_size=880, tightening_threshold=670, vexpand=True, child=child)


def clear(box):
    while first := box.get_first_child():
        box.remove(first)


def ask(parent, heading, body, yes_label, agreed):
    old = parent.get_focus()
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response('cancel', 'Go back')
    dialog.add_response('yes', yes_label)
    dialog.set_response_appearance('yes', Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response('cancel')
    dialog.set_close_response('cancel')
    def chosen(_, result):
        if dialog.choose_finish(result) == 'yes':
            agreed()
        elif old and old.get_root():
            old.grab_focus()
    dialog.choose(parent, None, chosen)


def info(parent, heading, body):
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response('ok', 'OK')
    dialog.set_close_response('ok')
    dialog.present(parent)


def open_folder(path):
    Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
