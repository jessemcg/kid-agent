"""Snapshot-only presentation hints. Games cannot choose native sizes or settings."""
import json

from ..games.files import IMPORT_CREDITS

HINT = 'kidagent-display.json'
PROFILE = {'profile': 'pixel-art'}
BLIND_FEAR = 'https://github.com/js13kgames/blind-fear'
VIEW_SIZE = (800, 600)


def _object(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def pixel_art(files):
    if HINT in files:
        raw = files[HINT]
        return len(raw) <= 256 and _object(raw) == PROFILE
    # Already-saved imports predate the optional hint. Identify the source,
    # not the display title or the child's local project/revision ID.
    source = _object(files.get(IMPORT_CREDITS, b'{}')).get('source')
    return isinstance(source, str) and source.lower() == BLIND_FEAR


def fit(width, height):
    w, h = VIEW_SIZE
    scale = min(width / w, height / h)
    return scale, (width - scale * w) / 2, (height - scale * h) / 2


def pixel_stage(view):
    from gi.repository import Graphene, Gsk, Gtk

    class PixelLayout(Gtk.LayoutManager):
        def do_measure(self, widget, orientation, for_size):
            return 0, 0, -1, -1

        def do_allocate(self, widget, width, height, baseline):
            if width > 0 and height > 0:
                scale, x, y = fit(width, height)
                origin = Graphene.Point().init(x, y)
                transform = Gsk.Transform().translate(origin).scale(scale, scale)
                widget.get_first_child().allocate(*VIEW_SIZE, -1, transform)

    stage = Gtk.Box()
    stage.set_layout_manager(PixelLayout())
    stage.set_overflow(Gtk.Overflow.HIDDEN)
    stage.append(view)
    return stage
