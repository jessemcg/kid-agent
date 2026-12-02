"""Fixed Wikimedia routes with bounded, credential-free HTTPS requests."""
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address, ip_network
import json
from queue import Empty, Queue
import re
import socket
from threading import Lock, Thread, Timer
from time import monotonic, time
from urllib.parse import unquote, urlencode, urlsplit

WIKIPEDIA = 'en.wikipedia.org'
COMMONS = 'commons.wikimedia.org'
THUMB_HOSTS = {'thumb.wikimedia.org', 'upload.wikimedia.org'}
USER_AGENT = 'KidAgent/0.1 (https://github.com/jessemcg/kid-agent)'
MAX_JSON = 512 * 1024
MAX_IMAGE = 2 * 1024 * 1024
RASTER_TYPES = {'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}
MIMES = frozenset(RASTER_TYPES.values())
NETWORK_ERRORS = (OSError, HTTPException, ValueError, RecursionError)
_GLOBAL_V6 = ip_network('2000::/3')
_throttle_lock = Lock()
_throttled_until = 0


class Throttled(OSError):
    pass


def _pause(retry_after=None):
    global _throttled_until
    try:
        seconds = (int(retry_after) if retry_after.isdecimal()
                   else parsedate_to_datetime(retry_after).timestamp() - time())
    except (AttributeError, OverflowError, TypeError, ValueError):
        seconds = 60
    with _throttle_lock:
        _throttled_until = max(_throttled_until, monotonic() + max(1, seconds))
    raise Throttled('Wikimedia asked Kid Agent to wait.')


def _remaining(deadline, allowed):
    if not allowed():
        raise InterruptedError('Wikimedia permission was withdrawn.')
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError('Wikimedia lookup timed out.')
    return left


def _ready(deadline, allowed):
    left = _remaining(deadline, allowed)
    with _throttle_lock:
        if monotonic() < _throttled_until:
            raise Throttled('Wikimedia asked Kid Agent to wait.')
    return left


def public_ip(value):
    address = ip_address(value)
    return (address.is_global and not address.is_multicast and not address.is_reserved
            and (address.version == 4 or (address in _GLOBAL_V6 and not address.sixtofour and not address.teredo)))


def _addresses(host, deadline, allowed):
    # System DNS has no per-call deadline. This worker can only resolve the
    # fixed hostname; it cannot open a socket after the parent times out.
    result = Queue(1)

    def resolve():
        try:
            result.put(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except OSError as exc:
            result.put(exc)

    Thread(target=resolve, daemon=True, name='kid-wikimedia-dns').start()
    try:
        records = result.get(timeout=_remaining(deadline, allowed))
    except Empty as exc:
        raise TimeoutError('Wikimedia DNS timed out.') from exc
    if isinstance(records, OSError):
        raise records
    if not records or any(family not in (socket.AF_INET, socket.AF_INET6) or not public_ip(address[0])
                          for family, _, _, _, address in records):
        raise ValueError('Wikimedia host did not resolve only to public addresses.')
    return records


class _Connection(HTTPSConnection):
    def __init__(self, host, deadline, allowed):
        super().__init__(host, timeout=_ready(deadline, allowed))
        self.deadline, self.allowed = deadline, allowed
        self._wire = None  # HTTPConnection may detach a close-delimited response.

    def connect(self):
        records = _addresses(self.host, self.deadline, self.allowed)
        # Prefer IPv4 where present, but do not retry on another address. Use
        # the checked sockaddr without re-resolving; TLS still checks hostname.
        family, socktype, proto, _, addr = next((r for r in records if r[0] == socket.AF_INET), records[0])
        with socket.socket(family, socktype, proto) as sock:
            sock.settimeout(_ready(self.deadline, self.allowed))
            sock.connect(addr)
            sock.settimeout(_ready(self.deadline, self.allowed))
            self._wire = self.sock = self._context.wrap_socket(sock, server_hostname=self.host, do_handshake_on_connect=False)
            self.sock.settimeout(_remaining(self.deadline, self.allowed))
            self.sock.do_handshake()
            _ready(self.deadline, self.allowed)

    def interrupt(self):
        if (sock := self._wire) is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _fetch(host, path, types, cap, deadline, allowed):
    con = _Connection(host, deadline, allowed)
    # A socket inactivity timeout alone does not bound slow trickles in TLS,
    # headers, or an individual read. Shutdown also unblocks those operations.
    timer = Timer(_remaining(deadline, allowed), con.interrupt)
    timer.daemon = True
    timer.start()
    try:
        _ready(deadline, allowed)
        con.request('GET', path, headers={'Accept': ', '.join(types), 'User-Agent': USER_AGENT})
        with con.getresponse() as reply:
            retry = reply.headers.get('Retry-After')
            if reply.status in (429, 503) or (reply.status in (403, 509) and retry):
                _pause(retry)
            mime = reply.headers.get_content_type()
            if reply.status != 200 or mime not in types:
                raise ValueError('Unexpected Wikimedia response.')
            if (length := reply.headers.get('Content-Length', '')).isdecimal() and int(length) > cap:
                raise ValueError('Wikimedia response was too large.')
            data = bytearray()
            while True:
                _remaining(deadline, allowed)
                chunk = reply.read1(min(16384, cap + 1 - len(data)))
                if not chunk:
                    _remaining(deadline, allowed)
                    return bytes(data), mime
                data.extend(chunk)
                if len(data) > cap:
                    raise ValueError('Wikimedia response was too large.')
    finally:
        timer.cancel()
        con.close()


def api(host, params, deadline, allowed):
    if host not in (WIKIPEDIA, COMMONS):
        raise ValueError('Unexpected Wikimedia API host.')
    path = '/w/api.php?' + urlencode(dict(action='query', format='json', formatversion=2, **params))
    raw, _ = _fetch(host, path, ('application/json',), MAX_JSON, deadline, allowed)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError('Unrecognized Wikimedia response.')
    if 'error' in data:
        error = data['error']
        if isinstance(error, dict) and error.get('code') in ('ratelimited', 'maxlag', 'readonly'):
            _pause()
        raise ValueError('Wikimedia could not complete the query.')
    _remaining(deadline, allowed)
    return data


def pages(data):
    result = data.get('query')
    rows = result.get('pages') if isinstance(result, dict) else None
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def page_id(value):
    return type(value) is int and 0 < value < 2**53


def https_url(raw, hosts):
    if (not isinstance(raw, str) or len(raw) > 2048 or '\\' in raw or not raw.isascii()
            or any(c.isspace() or not c.isprintable() for c in raw)):
        return None
    try:
        url = urlsplit(raw)
        if (url.scheme == 'https' and url.netloc in hosts and not url.fragment
                and not re.search(r'[\\\x00-\x1f\x7f]', unquote(url.path))
                and all(part not in ('.', '..') for part in unquote(url.path).split('/'))):
            return url
    except ValueError:
        pass
    return None


def thumbnail(raw):
    url = https_url(raw, THUMB_HOSTS)
    if not url or not re.fullmatch(r'/wikipedia/commons/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/[^/]+(?:/[^/]+)?', url.path):
        return None
    if unquote(url.path).count('/') != url.path.count('/'):
        return None
    return url


def download(raw, deadline, allowed):
    if (url := thumbnail(raw)) is None or not (mime := RASTER_TYPES.get(unquote(url.path).rsplit('.', 1)[-1].casefold())):
        raise ValueError('Invalid Commons thumbnail path.')
    # Drop tracking parameters. Request the advertised raster type explicitly:
    # Wikimedia may negotiate WebP from a .png URL if Accept permits both.
    return _fetch(url.netloc, url.path, (mime,), MAX_IMAGE, deadline, allowed)
