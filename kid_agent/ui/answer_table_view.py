"""Wrap selectable table cells at the answer width, as in Focus and Open Law Lens."""
from math import sqrt

from gi.repository import Gtk, Pango


def install_tables(view, tables, prefix=0):
    source = view.get_buffer()
    def at(offset):
        return source.get_iter_at_offset(prefix + offset)

    tags = source.get_tag_table()
    # Bound GTK work for model-supplied tables. Others retain tab-separated text.
    remaining = 512
    accepted = []
    for layout in tables:
        count = sum(map(len, layout[2]))
        if count <= remaining:
            accepted.append(layout)
            remaining -= count

    # Later anchors must not shift the offsets of earlier tables.
    for start, end, rows in reversed(accepted):
        hidden = tags.lookup('table-source') or source.create_tag('table-source', invisible=True)
        heading = tags.lookup('table-heading') or source.create_tag('table-heading', weight=Pango.Weight.BOLD)
        grid = Gtk.Grid(column_homogeneous=True, valign=Gtk.Align.START)
        grid.add_css_class('answer-table')
        weights = [max(1, min(8, round(sqrt(max(b-a for a, b in col))))) for col in zip(*rows)]
        for r, row in enumerate(rows):
            col = 0
            for weight, (a, b) in zip(weights, row):
                buf = Gtk.TextBuffer(tag_table=tags, enable_undo=False)
                buf.insert_range(buf.get_end_iter(), at(a), at(b))
                if r == 0:
                    buf.apply_tag(heading, *buf.get_bounds())
                cell = Gtk.TextView(buffer=buf, editable=False, cursor_visible=False,
                                    wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=7,
                                    right_margin=7, top_margin=4, bottom_margin=4)
                frame = Gtk.Frame()
                frame.set_child(cell)
                grid.attach(frame, col, r, weight, 1)
                col += weight
        anchor = source.create_child_anchor(at(start))
        source.apply_tag(hidden, at(start + 1), at(end + 1))
        view.add_child_at_anchor(grid, anchor)
        _fit_grid(view, grid)


def _fit_grid(view, grid):
    adjustment = view.get_hadjustment()

    def fit(*_):
        width = int(adjustment.get_page_size()) or view.get_width()
        grid.set_size_request(max(1, width - view.get_left_margin() - view.get_right_margin() - 4), -1)

    handler = adjustment.connect('notify::page-size', fit)
    def detach(widget, _):
        if widget.get_parent() is None:
            adjustment.disconnect(handler)

    grid.connect('notify::parent', detach)
    fit()
