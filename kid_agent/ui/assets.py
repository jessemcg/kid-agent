"""Bounded local raster covers; game content stays in WebKit."""
from pathlib import Path

from gi.repository import GdkPixbuf, Gtk

from ..games.files import snapshot
from .common import background, icon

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


def thumbnail(game, width=56, height=42):
    tile = Gtk.Overlay(width_request=width, height_request=height, overflow=Gtk.Overflow.HIDDEN,
                       valign=Gtk.Align.START, halign=Gtk.Align.START)
    tile.add_css_class('game-cover')
    fallback = icon('applications-games-symbolic', min(width, height) // 2)
    tile.set_child(fallback)

    def picture():
        if Path(game.cover).suffix not in RASTER:
            return None
        raw = snapshot(game.files, entry=False).get(game.cover)
        return decode(game.cover, raw, width * 2) if raw else None

    def show(pixbuf, error):
        if pixbuf is not None:
            art = Gtk.Picture.new_for_pixbuf(pixbuf)
            art.set_alternative_text(f'{game.title} game illustration')
            art.set_content_fit(Gtk.ContentFit.CONTAIN)
            tile.add_overlay(art)
            tile.set_measure_overlay(art, False)
            fallback.set_visible(False)

    background(picture, show)
    return tile
