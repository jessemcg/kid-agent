"""An asset index and raster-only parent previews. SVG/game content stays in WebKit."""
from pathlib import Path

from gi.repository import Adw, GdkPixbuf, Gtk

from .common import background, button, flow_add, section, text, vbox

RASTER = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif'}


def decode(name, raw, size=246):
    loader = GdkPixbuf.PixbufLoader.new_with_mime_type(RASTER[Path(name).suffix])
    good = []
    def limit(obj, width, height):
        good.append(0 < width <= 4096 and 0 < height <= 4096 and width * height <= 8_000_000)
        scale = min(size / max(width, height), 1) if good[-1] else 0
        obj.set_size(max(1, int(width * scale)), max(1, int(height * scale)))
    loader.connect('size-prepared', limit)
    try:
        loader.write(raw)
    finally:
        loader.close()
    if good == [True]:
        return loader.get_pixbuf()
    return None


def gallery(parent, files, title):
    dialog = Adw.Dialog(title=f'{title} · Game pictures', content_width=620, content_height=550)
    toolbar = Adw.ToolbarView()
    toolbar.add_top_bar(Adw.HeaderBar())
    grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3, row_spacing=12, column_spacing=12)
    view = vbox()
    view.append(text('Choose a picture to see it larger.'))
    view.append(grid)
    toolbar.set_content(section(view))
    dialog.set_child(toolbar)
    rows = [(name, raw) for name, raw in sorted(files.items()) if Path(name).suffix in RASTER]
    if not rows:
        view.append(text('No previewable pictures in this game yet.'))
    alive = True
    def closed(*_):
        nonlocal alive
        alive = False
    dialog.connect('closed', closed)
    for name, raw in rows:
        def enlarge(_, n=name, content=raw):
            larger = Adw.Dialog(title=n, content_width=670, content_height=550)
            tool = Adw.ToolbarView()
            tool.add_top_bar(Adw.HeaderBar())
            notice = text('Opening picture…')
            tool.set_content(notice)
            larger.set_child(tool)
            larger.present(parent)
            def ready(pixbuf, error):
                if pixbuf:
                    pic = Gtk.Picture.new_for_pixbuf(pixbuf)
                    pic.set_alternative_text(n)
                    tool.set_content(pic)
                else:
                    notice.set_label('This picture cannot be previewed.')
            background(lambda: decode(n, content, 880), ready)
        tile = button(name, enlarge)
        tile.set_size_request(125, 82)
        flow_add(grid, tile)
        def show(pic, error, b=tile, n=name):
            if alive and pic:
                column = vbox(4)
                picture = Gtk.Picture.new_for_pixbuf(pic)
                picture.set_size_request(115, 72)
                picture.set_alternative_text(n)
                column.append(picture)
                column.append(text(n, 'caption'))
                b.set_child(column)
        background(lambda n=name, contents=raw: decode(n, contents, 136), show)
    dialog.present(parent)
