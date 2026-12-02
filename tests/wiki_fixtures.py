"""Synthetic public topics and MediaWiki response shapes, no network."""
from urllib.parse import quote

from kid_agent.learn.search import Article


def article(id, title, excerpt, match=''):
    return Article(id, title, 'https://en.wikipedia.org/wiki/' + quote(title.replace(' ', '_')), excerpt, match)


PHASE = article(20424, 'Lunar phase', 'The visible lit part of the Moon changes. A waxing crescent grows wider.')
ECLIPSE = article(17823, 'Lunar eclipse', 'A lunar eclipse is when the Moon travels into the shadow cast by Earth.')
GERMINATION = article(19026, 'Germination', 'Germination stages describe how a seed starts growing.')
DRUM = article(67580, 'Snare drum', 'Snare wires vibrate against the lower drumhead.')


def pages(*rows):
    return {'query': {'pages': list(rows)}}


def wiki(a, index=1, **extra):
    return dict(pageid=a.page_id, title=a.title, ns=0, canonicalurl=a.url, extract=a.excerpt, snippet=a.match,
                index=index, **extra)


def embedded(a, *names, lead=''):
    return pages(dict(pageid=a.page_id, pageimage=lead, images=[dict(title=f'File:{name}') for name in names]))


def commons(id, name, description='', *, mime='image/png', mediatype='BITMAP', thumb=None, **meta):
    base = quote(name.replace(' ', '_'), safe='()')
    rendered = base + '.png' if mime == 'image/svg+xml' else base
    url = f'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/{base}/500px-{rendered}'
    info = dict(Artist='<a href="https://commons.wikimedia.org/wiki/User:Fixture">Fixture Artist</a>',
                License='cc-by-sa-4.0', LicenseShortName='CC BY-SA 4.0',
                LicenseUrl='https://creativecommons.org/licenses/by-sa/4.0/', ImageDescription=description)
    info.update(meta)
    return dict(pageid=id, title=f'File:{name}', ns=6, imageinfo=[dict(
        mime=mime, mediatype=mediatype, thumburl=thumb or url, extmetadata={k: {'value': v} for k, v in info.items()})])


def raster(width=300, height=180, color=0x507db4ff):
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf
    buf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, width, height)
    buf.fill(color)
    return buf.save_to_bufferv('png', [], [])[1]
