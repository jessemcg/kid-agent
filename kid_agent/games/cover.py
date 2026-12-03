"""Turn a worker's self-contained illustration into a fixed-size shelf PNG."""
import re
from xml.etree import ElementTree as ET

PATH = 'assets/cover.png'
SVG = 'http://www.w3.org/2000/svg'
TAGS = set('g defs path rect ellipse circle polygon polyline line linearGradient radialGradient stop'.split())
ATTRS = set('viewBox x y width height rx ry cx cy r fx fy x1 y1 x2 y2 d points fill stroke stroke-width stroke-linecap stroke-linejoin fill-rule opacity fill-opacity stroke-opacity transform id offset stop-color stop-opacity gradientUnits gradientTransform'.split())
# No CSS escapes, quotes, URI schemes, selectors, or external references. The
# only paint-server syntax supported is a simple local gradient identifier.
VALUE = re.compile(r'[a-zA-Z0-9#.,%+()\s-]+', re.ASCII)


def render(svg):
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf, GLib

    if not isinstance(svg, str) or not 0 < len(svg) <= 24000 or '<!' in svg or '<?' in svg:
        raise ValueError('Use a small standalone SVG without declarations.')
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise ValueError('Cover SVG is not well formed.') from exc
    for i, node in enumerate(root.iter()):
        tag = node.tag.removeprefix('{' + SVG + '}')
        allowed = tag == 'svg' if node is root else tag in TAGS
        if i >= 256 or not allowed:
            raise ValueError('Use at most 256 SVG drawing elements, groups or gradients.')
        node.tag = tag
        if (node.text or '').strip() or (node.tail or '').strip():
            raise ValueError('Use an illustration without lettering or embedded content.')
        for key, value in node.attrib.items():
            if (key not in ATTRS or not VALUE.fullmatch(value) or
                ('url' in value.lower() and not re.fullmatch(r'url\(#[A-Za-z][\w-]*\)', value, re.ASCII))):
                raise ValueError(f'Unsupported SVG cover attribute: {key[:40]}.')
    root.attrib.setdefault('viewBox', '0 0 320 240')
    root.attrib.update(xmlns=SVG, width='320', height='240')
    try:
        loader = GdkPixbuf.PixbufLoader.new_with_type('svg')
        loader.write(ET.tostring(root, encoding='utf-8'))
        loader.close()
        pixels = loader.get_pixbuf()
        if pixels is None or (pixels.get_width(), pixels.get_height()) != (320, 240):
            raise ValueError('Could not render the cover at thumbnail size.')
        if pixels.get_has_alpha() and not any(pixels.get_pixels()[3::4]):
            raise ValueError('The cover is empty. Draw a visible subject.')
        ok, png = pixels.save_to_bufferv('png', [], [])
        if not ok:
            raise ValueError('Could not encode the cover.')
        return bytes(png)
    except GLib.Error as exc:
        raise ValueError('Cover rendering is unavailable or the SVG could not be rendered.') from exc
