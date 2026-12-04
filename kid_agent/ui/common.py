from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gio, GLib, Gtk, Pango

EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix='kid-io')
PAGE_TOP_INSET = 22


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
    wrapper = Gtk.FlowBoxChild(child=widget, focusable=False)
    wrapper.add_css_class('action-wrapper')
    flow.append(wrapper)


def pill_flow():
    return Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=6, row_spacing=5,
                       min_children_per_line=1, max_children_per_line=3, halign=Gtk.Align.START,
                       css_classes=['question-choices'])


def pill(flow, label, choose):
    option = button(label, choose)
    option.set_halign(Gtk.Align.START)
    option.add_css_class('question-pill')
    caption = option.get_child()
    caption.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    caption.set_natural_wrap_mode(Gtk.NaturalWrapMode.NONE)
    caption.set_max_width_chars(72)
    caption.set_justify(Gtk.Justification.LEFT)
    flow_add(flow, option)
    return option


def text(value='', style=None):
    label = Gtk.Label(label=value, xalign=0, wrap=True, selectable=False)
    if style:
        label.add_css_class(style)
    return label


def view_title(view):
    label = text({'learn': 'What are you curious about?',
                  'play': 'Pick a game.',
                  'create': 'Make your own game.'}[view], 'title-1')
    label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    label.set_accessible_role(Gtk.AccessibleRole.HEADING)
    label.add_css_class('view-title')
    label.add_css_class(f'{view}-title')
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
    child.set_margin_top(PAGE_TOP_INSET)
    child.set_margin_bottom(22)
    child.set_margin_start(18)
    child.set_margin_end(18)
    clamp = Adw.Clamp(maximum_size=880, tightening_threshold=670, child=child)
    return scrolled(clamp)


def conversation_layout(child, *, has_page_title=False):
    """Use the same margins and title alignment for conversation pages."""
    child.set_margin_start(14)
    child.set_margin_end(14)
    child.set_margin_top(PAGE_TOP_INSET if has_page_title else 8)
    child.set_margin_bottom(8)
    return Adw.Clamp(maximum_size=880, tightening_threshold=670, vexpand=True, child=child)


def clear(box):
    while first := box.get_first_child():
        box.remove(first)


def ask(parent, heading, body, yes_label, agreed, *, cancel_label='Go back', cancelled=None, destructive=True):
    old = parent.get_focus()
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response('cancel', cancel_label)
    dialog.add_response('yes', yes_label)
    dialog.set_response_appearance('yes', Adw.ResponseAppearance.DESTRUCTIVE if destructive
                                   else Adw.ResponseAppearance.SUGGESTED)
    dialog.set_default_response('cancel')
    dialog.set_close_response('cancel')
    def chosen(_, result):
        if dialog.choose_finish(result) == 'yes':
            agreed()
        else:
            if cancelled:
                cancelled()
            if old and old.get_mapped():
                old.grab_focus()
    dialog.choose(parent, None, chosen)


def info(parent, heading, body):
    dialog = Adw.AlertDialog(heading=heading, body=body)
    dialog.add_response('ok', 'OK')
    dialog.set_close_response('ok')
    dialog.present(parent)


def open_folder(path):
    if not Gio.AppInfo.launch_default_for_uri(path.as_uri(), None):
        raise OSError('The file manager did not open.')


def trash_folder(path):
    if not Gio.File.new_for_path(str(path)).trash(None):
        raise OSError('Desktop Trash is unavailable.')
