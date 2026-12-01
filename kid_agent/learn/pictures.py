"""Fixed, credited, hash-pinned assets. Never downloads a model-supplied URL."""
import hashlib
from http.client import HTTPSConnection
import re
import ssl
from time import monotonic
from urllib.parse import urlsplit

from ..paths import RESOURCES, manifest

HOSTS = {'images-assets.nasa.gov', 'svs.gsfc.nasa.gov', 'upload.wikimedia.org'}
MAX_BYTES = 3 * 1024 * 1024


def pictures():
    return {p['id']: p for p in manifest(RESOURCES / 'pictures.json')['pictures']}


def matches(query, index):
    # Match reviewed terms as whole words or phrases, not generic colors or
    # fragments of longer words ("red planet" is Mars; "red leaf" is not).
    words = ' ' + ' '.join(re.findall(r'[a-z]+', query.lower())) + ' '
    return [p for p in index.values() if any(f' {term} ' in words for term in p['terms'])][:4]


def fetch(picture):
    url = urlsplit(picture['url'])
    if url.scheme != 'https' or url.netloc not in HOSTS or url.query or url.fragment or not url.path.startswith('/'):
        raise ValueError('Picture address not approved.')
    start = monotonic()
    connection = HTTPSConnection(url.netloc, timeout=5, context=ssl.create_default_context())
    try:
        connection.request('GET', url.path, headers={'Accept': picture['mime'], 'User-Agent': 'KidAgent/0.1 (https://github.com/jessemcg/kid-agent)'})
        response = connection.getresponse()
        if response.status != 200 or response.headers.get_content_type() != picture['mime']:
            raise ValueError('Picture host did not return the approved image.')
        raw = bytearray()
        while chunk := response.read1(16384):
            raw.extend(chunk)
            if len(raw) > MAX_BYTES or monotonic() - start > 12:
                raise ValueError('Picture exceeded its download limits.')
        if hashlib.sha256(raw).hexdigest() != picture['sha256']:
            raise ValueError('Picture does not match the reviewed copy.')
    finally:
        connection.close()
    # The digest authenticates the bytes before handing them to a decoder.
    import gi
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf
    decoder = GdkPixbuf.PixbufLoader.new_with_mime_type(picture['mime'])
    acceptable = []
    def prepare(loader, width, height):
        acceptable.append(0 < width <= 3200 and 0 < height <= 3200 and width * height <= 7_000_000)
        if not acceptable[-1]:
            loader.set_size(1, 1)
    decoder.connect('size-prepared', prepare)
    try:
        decoder.write(bytes(raw))
    finally:
        decoder.close()
    if acceptable != [True] or decoder.get_pixbuf() is None:
        raise ValueError('Picture dimensions are not supported.')
    return decoder.get_pixbuf()
