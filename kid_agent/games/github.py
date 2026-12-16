"""Bounded public, commit-pinned GitHub source. Never a checkout or a general fetcher."""
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha1
from http.client import HTTPException, HTTPSConnection
from ipaddress import ip_address, ip_network
import json
from pathlib import PurePosixPath
from queue import Empty, Queue
import re
import socket
from threading import Event, Lock, Thread
from time import monotonic, time
from urllib.parse import quote

from . import cover, web_release
from .files import COUNT, FILE, MIB, MIME, TOTAL, IMPORT_CREDITS, TEXT, path_parts, size_error, validate, validate_bytes
from ..paths import encode

API = 'api.github.com'
RAW = 'raw.githubusercontent.com'
LINK = re.compile(r'https://github\.com/([a-z0-9][a-z0-9-]{0,38})/([a-z0-9_.-]{1,100})/?', re.I | re.ASCII)
LINK_LIKE = re.compile(r'(?:https?://(?:[^/@\s]+@)?)?(?:www\.)?github\.com(?::[^/\s]+)?/\S+', re.I | re.ASCII)
OID = re.compile(r'[0-9a-f]{40}')
TREE_LIMIT = 2000
MEDIA = MIME.keys() - TEXT - {'.wasm'}
PAGE = 50
NOTICE_LIMIT = 192 * 1024
NOTICE = re.compile(r'(licen[cs]es?|copying|notices?|copyright|credits|authors|attribution|readme)(?:[._-].*)?', re.I)
INLINE_NOTICE = re.compile(r'copyright|\(c\)\s*\d{4}\b|©|SPDX-License-Identifier|@author|@license', re.I)
UNSUPPORTED = {'.wasm'}  # Cannot assume the preferred editable source is present.
PUBLIC_V6 = ip_network('2000::/3')
_throttle_lock = Lock()
_throttled_until = 0.


@dataclass(frozen=True)
class RepositoryLink:
    owner: str
    name: str

    @property
    def url(self):
        return f'https://github.com/{self.owner}/{self.name}'


def parse_link(value):
    if isinstance(value, str) and (match := LINK.fullmatch(value.strip())):
        owner, name = match.groups()
        if name.lower().endswith('.git'):
            name = name[:-4]
        if name not in ('', '.', '..') and not name.startswith('.'):
            return RepositoryLink(owner, name)
    raise ValueError('Paste a public GitHub repository link, like https://github.com/owner/game.')


def _public(value):
    ip = ip_address(value)
    return (ip.is_global and not ip.is_reserved and not ip.is_multicast
            and (ip.version == 4 or ip in PUBLIC_V6 and not ip.sixtofour and not ip.teredo))


def _left(deadline, canceled):
    if canceled.is_set():
        raise InterruptedError('The import was stopped.')
    left = deadline - monotonic()
    if left <= 0:
        raise TimeoutError('GitHub took too long to respond.')
    return left


def _addresses(host, deadline, canceled):
    queue = Queue(1)

    def resolve():
        try:
            queue.put(socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
        except OSError as exc:
            queue.put(exc)

    Thread(target=resolve, daemon=True, name='kid-github-dns').start()
    while True:
        try:
            rows = queue.get(timeout=min(.05, _left(deadline, canceled)))
            break
        except Empty:
            pass
    if isinstance(rows, OSError):
        raise rows
    if not rows or any(family not in (socket.AF_INET, socket.AF_INET6) or not _public(addr[0])
                       for family, _, _, _, addr in rows):
        raise ValueError('GitHub did not resolve only to public addresses.')
    return rows


class _Connection(HTTPSConnection):
    # No proxy, ambient auth, redirect, DNS rebinding, or fallback address.
    def __init__(self, host, deadline, canceled):
        super().__init__(host, timeout=_left(deadline, canceled))
        self.deadline, self.canceled = deadline, canceled
        self.wire = None

    def connect(self):
        rows = _addresses(self.host, self.deadline, self.canceled)
        family, kind, proto, _, addr = next((r for r in rows if r[0] == socket.AF_INET), rows[0])
        with socket.socket(family, kind, proto) as transport:
            self.wire = transport
            transport.settimeout(_left(self.deadline, self.canceled))
            transport.connect(addr)
            self.wire = self.sock = self._context.wrap_socket(transport, server_hostname=self.host,
                                                              do_handshake_on_connect=False)
            self.sock.settimeout(_left(self.deadline, self.canceled))
            self.sock.do_handshake()
            _left(self.deadline, self.canceled)


class SourceUnavailable(ValueError):
    """GitHub declined access to this particular resource."""


def _status(code, headers):
    global _throttled_until
    retry = headers.get('Retry-After', '')
    if code in (429, 503) or code == 403 and (retry or headers.get('X-RateLimit-Remaining') == '0'):
        try:
            delay = int(retry) if retry else int(headers.get('X-RateLimit-Reset', '0')) - time()
        except ValueError:
            delay = 60
        with _throttle_lock:
            _throttled_until = max(_throttled_until, monotonic() + min(86400, max(60, delay)))
        raise ValueError('GitHub asked Kid Agent to wait. Try again later.')
    if code in (403, 404, 451):
        raise SourceUnavailable('This public GitHub source is not available.')
    if code != 200:
        raise ValueError('GitHub did not return the requested source. Redirects are not followed.')


def fetch(host, path, cap, deadline, canceled):
    if host not in (API, RAW) or not path.startswith('/'):
        raise ValueError('Unexpected GitHub route.')
    with _throttle_lock:
        if monotonic() < _throttled_until:
            raise ValueError('GitHub asked Kid Agent to wait. Try again later.')
    con = _Connection(host, deadline, canceled)
    done = Event()

    def interrupt():
        # Also bounds slow trickles during TLS, headers, or a single body read.
        while not done.wait(.05):
            if canceled.is_set() or monotonic() >= deadline:
                if (wire := con.wire) is not None:
                    try:
                        wire.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

    Thread(target=interrupt, daemon=True, name='kid-github-deadline').start()
    try:
        con.request('GET', path, headers={'User-Agent': 'KidAgent/0.1', 'Accept': (
            'application/vnd.github+json' if host == API else '*/*')})
        with con.getresponse() as reply:
            _left(deadline, canceled)
            _status(reply.status, reply.headers)
            if host == API and reply.headers.get_content_type() != 'application/json':
                raise ValueError('Unexpected GitHub response.')
            length = reply.headers.get('Content-Length', '')
            if length.isdecimal() and int(length) > cap:
                raise ValueError('GitHub source response was too large.')
            raw = bytearray()
            while True:
                _left(deadline, canceled)
                chunk = reply.read1(min(16384, cap + 1 - len(raw)))
                if not chunk:
                    break
                raw.extend(chunk)
                if len(raw) > cap:
                    raise ValueError('GitHub source response was too large.')
            _left(deadline, canceled)
            return bytes(raw)
    except (HTTPException, OSError) as exc:
        _left(deadline, canceled)
        raise ValueError('Could not read public GitHub source.') from exc
    finally:
        done.set()
        con.close()


def _oid(value):
    if not isinstance(value, str) or not OID.fullmatch(value):
        raise ValueError('GitHub did not identify a complete source revision.')
    return value


def _safe(name):
    # Strict characters also make raw URL construction and credit headings unambiguous.
    return (isinstance(name, str) and len(name) <= 400 and all(
        re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}', part) and not part.endswith('.')
        for part in name.split('/')))


def _release_path(path):
    # js13k repositories conventionally keep the submitted build in .website/.
    return isinstance(path, str) and path.endswith('.zip') and _safe(path.removeprefix('.website/'))


def _ancestors(path):
    yield ''
    parts = path.split('/')
    for i in range(1, len(parts)):
        yield '/'.join(parts[:i]) + '/'


@dataclass(frozen=True)
class Entry:
    path: str
    mode: str
    oid: str
    size: int

    @property
    def oversize(self):
        return size_error(self.path, self.size) if self.size > FILE else None

    @property
    def regular(self):
        return self.mode in ('100644', '100755')


@dataclass(frozen=True)
class Credits:
    source: str
    commit: str
    license: str
    notices: tuple[tuple[str, str], ...]
    selection: tuple[tuple[str, str], ...]
    date: str
    changed: tuple[str, ...]

    def data(self):
        return encode(dict(schema=1, source=self.source, commit=self.commit, license=self.license,
                           notices=dict(self.notices), source_files=dict(self.selection), modified=self.changed,
                           adaptation_date=self.date,
                           adaptation='Adapted for offline play with Kid Agent. The editable adaptation is in this revision; '
                                      'the original files and their authors are recorded at the pinned source.'))

    def upstream(self):
        intro = (f'Source: {self.source}\nCommit: {self.commit}\nLicense: {self.license}\n'
                 f'Adapted for offline play with Kid Agent on {self.date}. See the playable revision for editable source.\n')
        mapping = ''.join(f'{dest} <- {source}{" (adapted)" if dest in self.changed else ""}\n'
                          for dest, source in self.selection)
        return (intro + mapping + ''.join(f'\n===== {name} =====\n{content}\n' for name, content in self.notices)).encode()


class GitHubSource:
    def __init__(self, link, *, transport=fetch, pinned=None):
        self.link = link
        self.pinned = _oid(pinned) if pinned is not None else None  # internal acceptance probe only
        self.transport = transport
        self.date = datetime.now(UTC).date().isoformat()
        self.canceled = Event()
        self.seconds = 600.
        self.commit = self.entries = self.license = self.failure = None
        self.cache = {}
        self.unavailable_notices = set()
        self.selection = {}
        self.release_originals = {}
        self.release_notices = {}

    def close(self):
        self.canceled.set()

    def check(self):
        if self.canceled.is_set():
            raise InterruptedError('The import was stopped.')
        if self.failure is not None:
            raise ValueError(self.failure)

    def _request(self, host, path, cap, *, optional=False):
        self.check()
        start = monotonic()
        try:
            deadline = start + min(self.seconds, 120. if cap > 10 * MIB else 10.)
            _left(deadline, self.canceled)
            raw = self.transport(host, path, cap, deadline, self.canceled)
            _left(deadline, self.canceled)
            if not isinstance(raw, bytes) or len(raw) > cap:
                raise ValueError('GitHub source response was too large.')
            return raw
        except (OSError, ValueError) as exc:
            if not (optional and isinstance(exc, SourceUnavailable)):
                self.failure = str(exc)
            raise
        finally:
            self.seconds -= monotonic() - start

    def _api(self, route):
        raw = self._request(API, f'/repos/{self.link.owner}/{self.link.name}{route}', 1024 * 1024)
        try:
            row = json.loads(raw)
        except (ValueError, RecursionError) as exc:
            raise ValueError('Invalid GitHub source response.') from exc
        if not isinstance(row, dict):
            raise ValueError('Invalid GitHub source response.')
        return row

    def resolve(self):
        self.check()
        if self.entries is not None:
            return
        try:
            repo = self._api('')
            if repo.get('private') is not False or repo.get('visibility') != 'public':
                raise ValueError('Only public GitHub repositories can be imported.')
            branch = repo.get('default_branch')
            if (not isinstance(branch, str) or not 1 <= len(branch) <= 200 or '..' in branch
                    or any(not part or part.startswith('.') for part in branch.split('/'))
                    or re.search(r'[\x00-\x20\x7f~^:?*\[\\]', branch)):
                raise ValueError('No default branch is available.')
            response = self._api('/commits/' + quote(self.pinned or branch, safe=''))
            commit, tree = _oid(response['sha']), _oid(response['commit']['tree']['sha'])
            if self.pinned is not None and self.pinned != commit:
                raise ValueError('GitHub did not return the requested commit.')
            response = self._api(f'/git/trees/{tree}?recursive=1')
            rows = response['tree']
            if response.get('sha') != tree or response.get('truncated') is not False or not isinstance(rows, list) or len(rows) > TREE_LIMIT:
                raise ValueError('This GitHub source tree is incomplete or too large.')
            entries = {}
            for row in rows:
                path, mode, kind, oid = row['path'], row['mode'], row['type'], _oid(row['sha'])
                size = row.get('size', -1)
                modes = {'blob': ('100644', '100755', '120000'), 'tree': ('040000',), 'commit': ('160000',)}
                if (not isinstance(path, str) or not path or path in entries or mode not in modes.get(kind, ())
                        or type(size) is not int or (kind == 'blob' and size < 0)):
                    raise ValueError('This GitHub source tree is invalid.')
                entries[path] = Entry(path, mode, oid, size)
            for name in entries:
                if any((p := entries.get(parent[:-1])) is None or p.mode != '040000'
                       for parent in _ancestors(name) if parent):
                    raise ValueError('This GitHub source tree is incomplete.')
            # Informational repository label, not a permission or pinned-file check.
            metadata = repo.get('license')
            label = metadata.get('spdx_id') if isinstance(metadata, dict) else None
            self.license = (label if isinstance(label, str) and re.fullmatch(r'[\w.+-]{1,80}', label, re.ASCII)
                            and label != 'NOASSERTION' else 'Not identified')
            self.path_counts = Counter(name.casefold() for name in entries)
            self.commit, self.entries = commit, entries
        except (KeyError, TypeError, UnicodeError, ValueError) as exc:
            self.failure = str(exc) if isinstance(exc, ValueError) else 'GitHub source information is incomplete.'
            self.entries = None
            raise ValueError(self.failure) from exc

    def _entry(self, path, *, release=False):
        if (not (_release_path(path) if release else _safe(path))
                or (entry := self.entries.get(path)) is None or not entry.regular
                or any(self.path_counts[name.rstrip('/').casefold()] != 1
                       for name in (*tuple(_ancestors(path))[1:], path))):
            raise ValueError('That source is missing, linked, ambiguous, or has an unsafe path.')
        if entry.oversize:
            raise ValueError(entry.oversize)
        return entry

    def _blob(self, entry, *, optional=False):
        self.check()
        if entry.path not in self.cache:
            if len(self.cache) >= COUNT or sum(map(len, self.cache.values())) + entry.size > TOTAL:
                raise ValueError('Too much GitHub source was requested.')
            raw = self._request(RAW, f'/{self.link.owner}/{self.link.name}/{self.commit}/{quote(entry.path)}', entry.size,
                                optional=optional)
            digest = sha1(f'blob {len(raw)}\0'.encode())
            digest.update(raw)
            if len(raw) != entry.size or digest.hexdigest() != entry.oid:
                self.failure = 'Downloaded bytes did not match the pinned GitHub tree.'
                raise ValueError(self.failure)
            if raw.lstrip().startswith(b'version https://git-lfs.github.com/spec/'):
                raise ValueError('Large-file pointers cannot be imported.')
            self.cache[entry.path] = raw
        return self.cache[entry.path]

    def _text(self, entry, *, optional=False):
        try:
            text = self._blob(entry, optional=optional).decode('utf-8')
        except UnicodeError as exc:
            raise ValueError('Source text must be editable UTF-8.') from exc
        if '\0' in text:
            raise ValueError('Source text contains invalid characters.')
        return text

    def _notices(self, paths, inline):
        paths = tuple(paths)
        scopes = {''} | {folder for path in paths for folder in _ancestors(path)}
        sidecars = {prefix for path in paths for prefix in (path + '.', path.rsplit('.', 1)[0] + '.')}
        names = set()
        for name in self.entries:
            parent, _, base = name.rpartition('/')
            folder = parent + '/' if parent else ''
            if folder in scopes and (NOTICE.fullmatch(base) or base.casefold() == 'reuse.toml'):
                names.add(name)
            for prefix in sidecars:
                if name.casefold().startswith(prefix.casefold()) and NOTICE.fullmatch(name[len(prefix):]):
                    names.add(name)
        result = []
        remaining = NOTICE_LIMIT
        for name in sorted(names)[:24]:
            try:
                entry = self._entry(name)
                if entry.size > remaining or name in self.unavailable_notices:
                    continue
                text = self._text(entry, optional=True)
            except SourceUnavailable:
                self.check()
                self.unavailable_notices.add(name)  # This pinned import will not retry optional misses.
                continue
            except ValueError:
                self.check()  # Never ignore cancellation, transport or integrity failures.
                continue  # Unsafe, non-text or over budget: the pinned source link remains.
            result.append((name, text))
            remaining -= entry.size
        for name, text in sorted(inline):
            size = len(text.encode())
            if size <= remaining:
                result.append((name, text))
                remaining -= size
        return tuple(result)

    def inventory(self, offset):
        self.resolve()
        if type(offset) is not int or not 0 <= offset <= TREE_LIMIT:
            raise ValueError('Invalid inventory offset.')
        files = [dict(path=e.path, size=e.size) for e in self.entries.values()
                 if (_safe(e.path) or _release_path(e.path)) and e.regular]
        files.sort(key=lambda row: (not _release_path(row['path']), row['path'].count('/'), row['path']))
        for row in files[offset:offset+PAGE]:
            if reason := self.entries[row['path']].oversize:
                row['blocked'] = reason
        return dict(source=self.link.url, commit=self.commit, license=self.license, adaptation_date=self.date,
                    files=files[offset:offset+PAGE],
                    next=offset+PAGE if len(files) > offset+PAGE else None)

    def read(self, path, offset):
        self.resolve()
        entry = self._entry(path)
        ext = PurePosixPath(path).suffix
        if ext not in TEXT | {'.txt', '.md'} and not NOTICE.fullmatch(PurePosixPath(path).name):
            raise ValueError('Only source text and notices can be read.')
        if type(offset) is not int or not 0 <= offset <= FILE:
            raise ValueError('Invalid source offset.')
        text = self._text(entry)
        return dict(text=text[offset:offset+18000], next=offset+18000 if len(text) > offset+18000 else None)

    def _expand(self, selections):
        for row in selections:
            if not isinstance(row, dict) or row.keys() != {'source', 'path'}:
                raise ValueError('Each selected file needs a source and destination path.')
            source, dest = row['source'], row['path']
            if not isinstance(source, str) or not source.endswith('/'):
                yield source, dest
                continue
            path_parts(source[:-1], directory=True)
            if source != dest:
                raise ValueError('Use the same source and destination for a media folder.')
            found = False
            for name in self.entries:
                if name.startswith(source) and PurePosixPath(name).suffix in MEDIA:
                    found = True
                    yield name, name
            if not found:
                raise ValueError('No supported binary media in that folder.')

    def stage(self, files, selections):
        self.resolve()
        if not isinstance(selections, list) or not 1 <= len(selections) <= COUNT:
            raise ValueError('Choose a nonempty bounded batch of source files.')
        plan, sources = {}, set(self.selection.values())
        for source, dest in self._expand(selections):
            if len(files) + len(plan) + 2 + (cover.PATH not in files) > COUNT:
                raise ValueError(f'The imported game is too large: at most {COUNT:,} files including credits and cover.')
            path_parts(dest)
            path_parts(source)  # the original must also be an allowed, non-metadata type
            entry = self._entry(source)
            ext = PurePosixPath(dest).suffix
            if (ext in UNSUPPORTED or ext != PurePosixPath(source).suffix or dest.casefold() in (cover.PATH, IMPORT_CREDITS)
                    or PurePosixPath(source).name.casefold() == IMPORT_CREDITS or dest in files or dest in plan or source in sources):
                raise ValueError('Source type, reserved destination, or duplicate selection is not allowed.')
            plan[dest] = entry
            sources.add(source)
        folders = {}
        for name in (*files, *plan, IMPORT_CREDITS):
            for p in (*tuple(_ancestors(name))[1:], name):
                key = p.rstrip('/').casefold()
                if folders.setdefault(key, p) != p:
                    raise ValueError('File or folder names collide.')
        if sum(map(len, files.values())) + sum(e.size for e in plan.values()) > TOTAL:
            raise ValueError(f'The imported game is too large: the total limit is {TOTAL // MIB} MiB.')
        trial = dict(files)
        for dest, entry in plan.items():
            raw = self._blob(entry)
            validate_bytes(dest, raw)
            trial[dest] = raw
        validate(trial, entry=False)
        self.check()
        self.selection.update({dest: entry.path for dest, entry in plan.items()})
        return trial

    def stage_release(self, files, path):
        self.resolve()
        if files or self.selection:
            raise ValueError('Choose a release before staging or editing other files.')
        entry = self._entry(path, release=True)
        trial, notices = web_release.unpack(self._blob(entry), self.check, NOTICE, NOTICE_LIMIT)
        self.release_originals = {f'{path}!/{name}': data for name, data in trial.items()}
        self.release_notices = {f'{path}!/{name}': text for name, text in notices.items()}
        self.selection.update({name: f'{path}!/{name}' for name in trial})
        return trial

    def credits(self, files):
        self.check()
        if 'index.html' not in self.selection or not self.selection.keys() <= files.keys():
            raise ValueError('Keep the selected editable source and stage the real entry page as index.html.')
        changed, inline = [], list(self.release_notices.items())
        for dest, name in self.selection.items():
            original = self.release_originals[name] if name in self.release_originals else self.cache[name]
            if PurePosixPath(name).suffix not in TEXT:
                if original != files[dest]:
                    raise ValueError('Keep the selected original binary assets.')
                continue
            if original != files[dest]:
                changed.append(dest)
            # Don't allocate a list of every line in a large script or copy
            # an entire minified bundle into the notice accumulator.
            text = original.decode()
            lines = []
            remaining = NOTICE_LIMIT
            for match in re.finditer(r'[^\r\n]+', text):
                if match.end() - match.start() > remaining:
                    continue
                if INLINE_NOTICE.search(text, match.start(), match.end()):
                    line = match.group()
                    if len(line.encode()) > remaining:
                        continue
                    lines.append(line)
                    remaining -= len(line.encode()) + 1
            if lines:
                inline.append((f'{name} (inline notices)', '\n'.join(lines)))
        notices = self._notices({name.partition('!/')[0] for name in self.selection.values()}, inline)
        return Credits(self.link.url, self.commit, self.license, notices, tuple(sorted(self.selection.items())),
                       self.date, tuple(sorted(changed)))
