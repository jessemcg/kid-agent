"""Generate a local visual note so a Learn answer never needs an empty image slot."""
from random import Random
import re

import cairo
import gi
gi.require_version('PangoCairo', '1.0')
from gi.repository import Gdk, Pango, PangoCairo

MOTIFS = (
    (r'moon|orbit|space|star|planet|sun', '🌙'),
    (r'wave|ocean|tide|water|coast', '🌊'),
    (r'seed|plant|flower|leaf|root|sprout', '🌱'),
    (r'fog|weather|cloud|rain|snow|ice', '🌦'),
    (r'drum|sound|music|echo|vibration', '🎵'),
    (r'book|story|read|language|letter', '📖'),
    (r'math|fraction|number|triangle|symmetry', '🔢'),
    (r'machine|gear|bridge|engine|ramp|wheel', '⚙'),
    (r'computer|pixel|binary|program|screen', '💻'),
    (r'dinosaur|fossil|prehistoric', '🦕'),
    (r'owl|bird|animal|cat|dog|mammal', '🐾'),
    (r'light|prism|lens|shadow|color', '💡'),
)


def draw(subject, excerpt=''):
    """Render at 2× without a browser, external assets or model-generated markup."""
    rng = Random()
    hue = rng.choice(((.10, .36, .55), (.31, .21, .55), (.10, .40, .36), (.52, .24, .30)))
    text = ' '.join(subject.split())[:88]
    detail = ' '.join(excerpt.split())[:135]
    glyph = next((emoji for pattern, emoji in MOTIFS if re.search(pattern, text + ' ' + detail, re.I)), '✨')
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 430, 430)
    ctx = cairo.Context(surface)
    ctx.scale(2, 2)
    ctx.set_source_rgb(*hue)
    ctx.paint()
    for _ in range(14):
        x, y = rng.randrange(215), rng.randrange(215)
        ctx.arc(x, y, rng.uniform(2, 13), 0, 6.284)
        ctx.set_source_rgba(1, 1, 1, rng.uniform(.04, .16))
        ctx.fill()
    ctx.arc(107.5, 49, 32, 0, 6.284)
    ctx.set_source_rgba(1, 1, 1, .16)
    ctx.fill()

    def label(value, y, font, lines):
        layout = PangoCairo.create_layout(ctx)
        layout.set_font_description(Pango.FontDescription.from_string(font))
        layout.set_width(179 * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_alignment(Pango.Alignment.CENTER)
        layout.set_height(-lines)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        layout.set_text(value, -1)
        ctx.move_to(18, y)
        ctx.set_source_rgb(1, 1, 1)
        PangoCairo.show_layout(ctx, layout)
        return layout.get_pixel_size()[1]

    label(glyph, 24, 'Sans 31px', 1)
    bottom = 89 + label(text, 89, 'Sans Bold 17px', 3)
    if detail and detail.casefold() != text.casefold():
        label(detail, bottom + 8, 'Sans 13px', 3)
    item = {'alt': 'KidAgent illustration: ' + text, 'caption': 'Illustration made by KidAgent'}
    return item, Gdk.pixbuf_get_from_surface(surface, 0, 0, 430, 430)
