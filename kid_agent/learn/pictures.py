"""Select one credited, relevant Commons illustration for a settled answer."""
from dataclasses import dataclass
from hashlib import sha256
import re
from time import monotonic
from urllib.parse import quote, unquote

from . import wikimedia as web
from .search import Article, SearchError, plain, topic, unsuitable, word_sequence, words
from .turn import Lookup

_FILES = re.compile(r'\.(?:jpe?g|png|webp|svg)$', re.I)
_FILE_MIME = {**web.RASTER_TYPES, 'svg': 'image/svg+xml'}
_BRANDING = re.compile(r'\b(?:logo|icon|pictogram|button|wordmark|placeholder|disambig\w*|wikimedia|wikipedia|'
                       r'edit clear|question book|ambox|stub|portal|file missing)\b', re.I)
_FLAGS = re.compile(r'\b(?:copyright violation|copyright status disputed|copyvio|non.free|'
                    r'deletion requests?|pending deletion|missing (?:permission|license|source)|no permission|'
                    r'not suitable for work|sexually explicit|graphic violence)\b', re.I)
_DIAGRAM = re.compile(r'\b(?:diagram|schematic|chart|cross.section|stages|cycle|cutaway|illustration)\b', re.I)
_NO_CREDIT = re.compile(r'^(?:own work|(?:unknown(?: author| artist| photographer)?[\W_]*)+|author unknown|anonymous|'
                        r'not (?:known|provided|specified)|not applicable|various|none|n/?a|[\W_]+)$', re.I)
_CREDIT_FIELDS = ('ImageDescription', 'ObjectName', 'Attribution', 'Artist', 'License', 'LicenseShortName',
                  'LicenseUrl', 'Restrictions', 'Categories', 'AttributionRequired', 'Copyrighted', 'UsageTerms')
_INFO = dict(prop='imageinfo', iiprop='url|mime|mediatype|extmetadata', iiurlwidth=500,
             iiextmetadatafilter='|'.join(_CREDIT_FIELDS), iiextmetadatalanguage='en')


@dataclass(frozen=True)
class PictureContext:
    articles: tuple[Article, ...]
    lookups: tuple[Lookup, ...]
    answer_words: frozenset[str]


@dataclass(frozen=True)
class Picture:
    metadata: dict
    pixbuf: object
    identities: frozenset


def _subject(context):
    """Choose a screened phrase and its best supporting article, not the last lookup."""
    options = []
    for lookup in context.lookups:
        try:
            query = topic(lookup.topic)
        except SearchError:
            continue
        options.append((query, lookup.page_id, False, query))
        if lookup.visual_focus:
            try:
                options.append((topic(lookup.visual_focus), lookup.page_id, True, query))
            except SearchError:
                pass
    if not options:
        return None, '', ''
    articles = [(article, words(article.title), words(article.excerpt)) for article in context.articles]
    shared = set.intersection(*(set(words(query)) for query, _, focus, _ in options if not focus))
    best = None
    for i, (query, linked, focus, base) in enumerate(options):
        wanted = words(query)
        detail = wanted - shared or wanted
        answer_hits = wanted & context.answer_words
        overlap = len(detail & answer_hits)
        supported_focus = focus and len(answer_hits) >= min(2, len(wanted)) and overlap > 0
        if focus and not supported_focus:
            continue
        for j, (article, title, excerpt) in enumerate(articles or [(None, frozenset(), frozenset())]):
            hits = (title | excerpt) & wanted
            # Don't attach a subject to an unrelated article after an evidence miss.
            relevant = article if len(hits) >= min(2, len(wanted)) or (article and article.page_id == linked) else None
            evidence = title | excerpt if relevant else frozenset()
            score = (supported_focus, overlap / len(detail), len(detail & evidence),
                     len(answer_hits) / len(wanted), len(wanted & title), len(answer_hits & evidence), -i, -j)
            if best is None or score > best[0]:
                best = score, relevant, query, base
    return best[1:]


def _file_name(value):
    if not isinstance(value, str) or not value.startswith('File:') or len(value) > 260:
        return ''
    name = value[5:].replace('_', ' ')
    if (not _FILES.search(name) or any(not c.isprintable() for c in name) or re.search(r'[|<>#\[\]{}\\/]', name)
            or unsuitable(name) or _BRANDING.search(name)):
        return ''
    return name


def _file_id(name):
    return 'file:' + name.casefold()


def _phrase(wanted, value):
    return f' {" ".join(word_sequence(wanted))} ' in f' {" ".join(word_sequence(value))} '


def _shortlist(article, data, query, answer_words, seen):
    row = next((p for p in web.pages(data) if p.get('pageid') == article.page_id and 'missing' not in p), {})
    lead = _file_name('File:' + row['pageimage']) if isinstance(row.get('pageimage'), str) else ''
    images = row.get('images')
    names = [lead, *(_file_name(p.get('title')) for p in images[:50] if isinstance(p, dict))] if isinstance(images, list) else [lead]
    wanted, title = words(query), words(article.title)
    support = words(article.excerpt) & answer_words
    eligible = {name for name in names if name and _file_id(name) not in seen}

    def rank(name):
        terms = words(_FILES.sub('', name))
        return (name != lead, not _phrase(query, name), -len(wanted & terms), -len(title & terms),
                -len(support & terms), name.casefold(), name)

    return sorted(eligible, key=rank)[:5], lead


def _license(meta):
    raw = meta('License').casefold()
    display = meta('LicenseShortName')
    link = meta('LicenseUrl', 260)
    required = meta('AttributionRequired').casefold()
    prescribed, artist = meta('Attribution', 300), meta('Artist', 300)
    credit = next((value for value in (prescribed, artist) if value and not _NO_CREDIT.fullmatch(value)), '')
    if unsuitable(credit) or unsuitable(display):
        return None
    if match := re.fullmatch(r'cc-(by(?:-sa)?)-(1\.0|2\.0|2\.5|3\.0|4\.0)', raw):
        code, version = match.groups()
        valid = f'https://creativecommons.org/licenses/{code}/{version}/'
        expected = f'CC {code.upper()} {version}'
        if not credit or display.casefold() != expected.casefold() or link.rstrip('/') + '/' != valid:
            return None
        return credit, expected, valid
    if raw in ('cc-zero', 'cc0', 'cc0-1.0') and display.casefold() in ('cc0', 'cc0 1.0', 'cc0 1.0 universal'):
        valid = 'https://creativecommons.org/publicdomain/zero/1.0/'
        if link.rstrip('/') + '/' != valid or (required == 'true' and not credit):
            return None
        return credit, 'CC0 1.0', valid
    if (raw in ('pd', 'public-domain', 'pd-old', 'pd-self', 'pd-us', 'pd-usgov', 'pdm')
            and display.casefold() == 'public domain' and meta('Copyrighted').casefold() == 'false'
            and (credit or required == 'false')):
        valid = 'https://creativecommons.org/publicdomain/mark/1.0/'
        if link and link.rstrip('/') + '/' != valid:
            return None
        return credit, 'Public domain', valid if link else ''
    return None


def _candidate(row, lead, article, query, answer_words, seen, *, embedded=False, base=''):
    name, ident = _file_name(row.get('title')), row.get('pageid')
    if (not name or not web.page_id(ident) or row.get('ns') != 6 or 'missing' in row or 'invalid' in row):
        return None
    identities = frozenset((_file_id(name), f'commons:{ident}'))
    if not seen.isdisjoint(identities):
        return None
    if not isinstance(infos := row.get('imageinfo'), list) or not infos or not isinstance(info := infos[0], dict):
        return None
    mime = info.get('mime')
    svg = mime == 'image/svg+xml' and name.casefold().endswith('.svg') and info.get('mediatype') == 'DRAWING'
    if (_FILE_MIME[name.rsplit('.', 1)[-1].casefold()] != mime
            or not (svg or (mime in web.MIMES and info.get('mediatype') == 'BITMAP'))):
        return None
    thumb = info.get('thumburl')
    url = web.thumbnail(thumb)
    if not url:
        return None
    path = unquote(url.path)
    original_name = path.split('/')[-2 if path.startswith('/wikipedia/commons/thumb/') else -1]
    if original_name.replace('_', ' ') != name:
        return None
    expected = _FILE_MIME.get(path.rsplit('.', 1)[-1].casefold())
    if expected not in web.MIMES or (svg and expected != 'image/png'):
        return None
    if not isinstance(extras := info.get('extmetadata'), dict):
        return None

    def meta(key, cap=700):
        entry = extras.get(key)
        return plain(entry.get('value'), cap) if isinstance(entry, dict) else ''

    description = meta('ImageDescription')
    object_name = meta('ObjectName', 180)
    if (unsuitable(f'{description} {object_name}') or _BRANDING.search(f'{description} {object_name}')
            or meta('Restrictions') or _FLAGS.search(' '.join((meta('Categories', 6400), meta('UsageTerms'), description, name)))):
        return None
    if not (licensed := _license(meta)):
        return None
    credit, license_name, license_url = licensed
    basename = _FILES.sub('', name)
    label = object_name or basename
    wanted = words(query)
    file_words, desc_words = words(basename), words(f'{description} {object_name}')
    known = file_words | desc_words
    title = words(article.title) if article else frozenset()
    detail = wanted - title or wanted
    lead = name == lead
    exact = _phrase(query, basename) or _phrase(query, description) or _phrase(query, object_name)
    specific = detail <= known and len(wanted & known) >= min(2, len(wanted))
    for direction, opposite in (('waxing', 'waning'), ('waning', 'waxing')):
        if direction in wanted and direction not in file_words:
            if (opposite in file_words or _phrase('full moon', basename) or _phrase('new moon', basename)
                    or (not specific and re.search(r'\bphase[ _-]+\d+\b', basename, re.I))):
                # An unidentified frame of a phase sequence could show the
                # wrong phase. A general overview of the cycle is still fine.
                return None
    if 'eclipse' in wanted and ((_phrase('lunar eclipse', query) and _phrase('solar eclipse', basename))
                                or (_phrase('solar eclipse', query) and _phrase('lunar eclipse', basename))):
        return None
    # A concrete focus is a preference, not a condition for showing an
    # illustration. On the article page, the lead already has an editorial
    # association with the topic. Other files need corroboration: article
    # membership can also include decorative files and unrelated thumbnails.
    representative = False
    if article and embedded:
        shared = known & words(article.excerpt) & answer_words
        representative = lead or bool(title and title <= known) or len(shared) >= 2
    elif not embedded:
        # Commons search position alone establishes no connection. A broader
        # result still has to match the screened lookup topic or article title.
        representative = any(anchor and anchor <= known for anchor in (words(base), title))
    if not (specific or representative):
        return None
    diagram = bool(svg or _DIAGRAM.search(f'{basename} {description}'))
    score = (specific, exact, not specific and lead, len(detail & known), len(wanted & known),
             len(answer_words & file_words), len(answer_words & known), diagram, lead, -ident)
    metadata = {'title': name, 'alt': label[:110], 'caption': label[:100], 'diagram': diagram, 'credit': credit,
                'license': license_name, 'license_url': license_url,
                'source': 'https://commons.wikimedia.org/wiki/File:' + quote(name.replace(' ', '_'), safe='()')}
    return score, thumb, expected, metadata, identities


def _signature(raw, mime):
    # Some raster loaders silently display only the first frame of an APNG or
    # animated WebP. Refuse animation at the container level as well.
    if mime == 'image/jpeg':
        return raw.startswith(b'\xff\xd8\xff') and raw.endswith(b'\xff\xd9')
    if mime == 'image/png' and raw.startswith(b'\x89PNG\r\n\x1a\n'):
        pos = 8
        while pos + 12 <= len(raw):
            size, kind = int.from_bytes(raw[pos:pos+4], 'big'), raw[pos+4:pos+8]
            pos += size + 12
            if kind == b'acTL':
                return False
            if kind == b'IEND':
                return size == 0 and pos == len(raw)
    if (mime == 'image/webp' and raw[:4] == b'RIFF' and raw[8:12] == b'WEBP'
            and int.from_bytes(raw[4:8], 'little') + 8 == len(raw)):
        pos = 12
        while pos + 8 <= len(raw):
            kind, size = raw[pos:pos+4], int.from_bytes(raw[pos+4:pos+8], 'little')
            if kind in (b'ANIM', b'ANMF') or (kind == b'VP8X' and size and raw[pos+8:pos+9] and raw[pos+8] & 2):
                return False
            pos += 8 + size + (size % 2)
        return pos == len(raw)
    return False


def _decode(raw, mime):
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf, GLib

    if not _signature(raw, mime):
        raise ValueError('Unsupported picture container or animation.')
    decoder = GdkPixbuf.PixbufLoader.new_with_mime_type(mime)
    sizes = []

    def size(loader, width, height):
        valid = 80 <= width <= 6000 and 80 <= height <= 6000 and width * height <= 16_000_000
        sizes.append(valid)
        if not valid:
            loader.set_size(1, 1)
        elif (longest := max(width, height)) > 640:
            loader.set_size(round(width * 640 / longest), round(height * 640 / longest))

    decoder.connect('size-prepared', size)
    try:
        try:
            decoder.write(raw)
        finally:
            decoder.close()
    except GLib.Error as error:
        raise ValueError('Invalid picture bytes.') from error
    pixbuf, animation = decoder.get_pixbuf(), decoder.get_animation()
    if sizes != [True] or pixbuf is None or (animation is not None and not animation.is_static_image()):
        raise ValueError('Unsupported picture dimensions or animation.')
    scaled = pixbuf.scale_simple(64, 64, GdkPixbuf.InterpType.BILINEAR)
    identity = 'pixels:' + sha256(scaled.get_pixels()).hexdigest()
    return pixbuf, identity


def _pool(data, lead, article, query, answer_words, seen, deadline, allowed, *, names=None, base=''):
    candidates = [item for row in web.pages(data)[:5] if (names is None or _file_name(row.get('title')) in names)
                  and (item := _candidate(row, lead, article, query, answer_words, seen, embedded=names is not None, base=base))]
    for _, url, expected, metadata, identities in sorted(candidates, key=lambda item: item[0], reverse=True)[:2]:
        try:
            raw, mime = web.download(url, deadline, allowed)
            if mime != expected:
                continue
            pixbuf, pixels = _decode(raw, mime)
        except (web.Throttled, TimeoutError, InterruptedError):
            raise
        except web.NETWORK_ERRORS:
            continue
        if pixels not in seen and allowed() and monotonic() < deadline:
            return Picture(metadata, pixbuf, identities | {pixels})
    return None


def find_picture(context, seen, allowed):
    """Search one article and at most one Commons fallback; send no answer text."""
    deadline = monotonic() + 12
    if not allowed():
        return None
    article, query, base = _subject(context)
    if not query:
        return None
    try:
        if article and web.page_id(article.page_id):
            try:
                data = web.api(web.WIKIPEDIA, dict(pageids=article.page_id, prop='pageimages|images',
                               pilicense='free', piprop='name', imlimit=50), deadline, allowed)
                names, lead = _shortlist(article, data, query, context.answer_words, seen)
                if names:
                    data = web.api(web.COMMONS, dict(titles='|'.join(f'File:{name}' for name in names), **_INFO), deadline, allowed)
                    picture = _pool(data, lead, article, query, context.answer_words, seen, deadline, allowed, names=names)
                    if picture:
                        return picture
            except (web.Throttled, TimeoutError, InterruptedError):
                raise
            except web.NETWORK_ERRORS:
                pass  # Unusable article pool; one fallback for this whole answer.
        # Long, sentence-like visual focuses often describe a relationship,
        # not words someone would use to label an image. In that case use the
        # shorter screened lookup topic for the single Commons search.
        commons_query = base if len(words(query)) > 3 and len(words(base)) < len(words(query)) else query
        data = web.api(web.COMMONS, dict(generator='search', gsrsearch=commons_query, gsrnamespace=6, gsrlimit=5, **_INFO), deadline, allowed)
        return _pool(data, '', article, query, context.answer_words, seen, deadline, allowed, base=base)
    except web.NETWORK_ERRORS:
        return None
