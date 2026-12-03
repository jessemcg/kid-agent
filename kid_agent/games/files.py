"""Read validated snapshots using directory descriptors, never following symlinks."""
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
from types import MappingProxyType
from urllib.parse import urlsplit, unquote

from .metadata import card_changes

MIME = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.mjs': 'text/javascript',
        '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
        '.webp': 'image/webp', '.gif': 'image/gif', '.svg': 'image/svg+xml', '.wav': 'audio/wav',
        '.ogg': 'audio/ogg', '.mp3': 'audio/mpeg', '.wasm': 'application/wasm', '.woff2': 'font/woff2'}
TEXT = {'.html', '.css', '.js', '.mjs', '.json', '.svg'}
COUNT, FILE, TOTAL = 96, 2 * 1024 * 1024, 12 * 1024 * 1024
PART = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}\Z')
RESERVED = {'project.json', 'pack.json', 'settings.json', 'package.json', 'license', 'notice', 'copying', 'upstream'}
DIR = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC


def path_parts(name, *, directory=False):
    parts = name.split('/') if isinstance(name, str) else []
    if not parts or len(parts) > 5 or any(not PART.fullmatch(p) or p.lower().split('.')[0] in RESERVED or p.lower() in RESERVED for p in parts):
        raise ValueError('That path is not allowed in a game.')
    if not directory and PurePosixPath(name).suffix not in MIME:
        raise ValueError('That file type is not allowed in a game.')
    return parts


def validate_bytes(name, raw):
    if len(raw) > FILE:
        raise ValueError('A game file is too large.')
    if PurePosixPath(name).suffix in TEXT:
        text = raw.decode('utf-8')
        if '\0' in text:
            raise ValueError('Invalid text file.')


def local_reference(files, path, reference):
    url = urlsplit(reference)
    name = unquote(url.path)
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(path), name)) if not name.startswith('/') else name.lstrip('/')
    if url.scheme or url.netloc or resolved not in files:
        raise ValueError(f'{path} must refer to existing local assets.')


CSS_URL = re.compile(r"\burl\(\s*['\"]?([^\s\)'\"]+)", re.I)
JS_IMPORT = re.compile(r"(?m)^\s*(?:import\s+|(?:import|export)\s+[^\n;]+?\s+from\s*)['\"]([^'\"\n]+)['\"]")


class Entry(HTMLParser):
    def __init__(self, files, path):
        super().__init__()
        self.files = files
        self.path = path
        self.has_html = False

    def handle_decl(self, decl):
        if decl.lower() == 'doctype html':
            self.has_html = True

    def handle_starttag(self, tag, attrs):
        self.has_html |= tag in {'html', 'body', 'canvas', 'main', 'div', 'script'}
        attrs = dict(attrs)
        if tag in {'base', 'iframe', 'object', 'embed', 'portal'} or tag == 'meta' and 'http-equiv' in attrs:
            raise ValueError('Game pages cannot embed other pages or redirect the player.')
        for key in ('src', 'poster', 'href'):
            if key not in attrs or key == 'href' and tag != 'link':
                continue
            local_reference(self.files, self.path, attrs[key] or '')
        if attrs.get('srcset'):
            for candidate in attrs['srcset'].split(','):
                local_reference(self.files, self.path, candidate.strip().split()[0] if candidate.strip() else '')


def validate(files, *, entry=True):
    if len(files) > COUNT or sum(map(len, files.values())) > TOTAL:
        raise ValueError('The game is too large.')
    folders = set()
    for name, raw in files.items():
        parts = path_parts(name)
        folders.update('/'.join(parts[:i]) for i in range(1, len(parts)))
        validate_bytes(name, raw)
    if folders.intersection(files):
        raise ValueError('File and folder names conflict.')
    if entry:
        html = files.get('index.html')
        if not html:
            raise ValueError('The game needs an index.html entry point.')
        for name, raw in files.items():
            ext = PurePosixPath(name).suffix
            if ext == '.html':
                parser = Entry(files, name)
                parser.feed(raw.decode())
                parser.close()
                if name == 'index.html' and not parser.has_html:
                    raise ValueError('index.html is not a playable HTML page.')
            elif ext in {'.css', '.js', '.mjs'}:
                expression = CSS_URL if ext == '.css' else JS_IMPORT
                for reference in expression.findall(raw.decode()):
                    if ext != '.css' or not reference.startswith('#'):
                        local_reference(files, name, reference)


def snapshot(root, *, entry=True):
    files = {}
    total = nodes = 0

    def walk(fd, prefix):
        nonlocal total, nodes
        with os.scandir(fd) as scan:
            for child in scan:
                nodes += 1
                if nodes > COUNT * 3:
                    raise ValueError('Too many game files or folders.')
                name = prefix + child.name
                if child.is_dir(follow_symlinks=False):
                    path_parts(name, directory=True)
                    dfd = os.open(child.name, DIR, dir_fd=fd)
                    try:
                        walk(dfd, name + '/')
                    finally:
                        os.close(dfd)
                    continue
                path_parts(name)
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
                with os.fdopen(os.open(child.name, flags, dir_fd=fd), 'rb') as stream:
                    st = os.fstat(stream.fileno())
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > FILE:
                        raise ValueError('Game files must be small regular files, not links or devices.')
                    raw = stream.read(min(FILE, TOTAL - total) + 1)
                    now = os.fstat(stream.fileno())
                    if (st.st_mtime_ns, st.st_ctime_ns, st.st_size) != (now.st_mtime_ns, now.st_ctime_ns, len(raw)):
                        raise ValueError('A game file changed during reading.')
                total += len(raw)
                if total > TOTAL or len(files) >= COUNT:
                    raise ValueError('The game is too large.')
                files[name] = raw
    # Reject intermediate symlinks too. Reads stay anchored to the opened directories.
    root = Path(root).absolute()
    fd = os.open('/', DIR)
    try:
        for part in root.parts[1:]:
            if part == '..':
                raise ValueError('Invalid game folder.')
            child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        walk(fd, '')
    finally:
        os.close(fd)
    validate(files, entry=entry)
    return files


def fingerprint(files):
    digest = sha256()
    for name, raw in sorted(files.items()):
        digest.update(name.encode() + b'\0' + sha256(raw).digest())
    return digest.hexdigest()


def materialize(root, files, *, entry=True):
    from ..paths import sync_dir
    validate(files, entry=entry)
    root.mkdir(mode=0o700)
    for name, raw in files.items():
        target = root.joinpath(*path_parts(name))
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with target.open('xb') as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    for here, dirs, _ in os.walk(root, topdown=False):
        sync_dir(Path(here))


@dataclass(frozen=True)
class Candidate:
    files: Mapping[str, bytes]
    card_changes: Mapping[str, str]


class FileBroker:
    """The model sees only this bounded in-memory overlay for a single staging job."""
    def __init__(self, files, *, card=None):
        self.files = dict(files)
        self.card = None if card is None else dict(card)
        self.candidate = None
        self.calls = 0

    @property
    def submitted(self):
        return self.candidate is not None

    def call(self, name, args):
        self.calls += 1
        if self.calls > 72:
            raise ValueError('This build reached its tool limit.')
        if self.submitted:
            raise ValueError('The build has already been submitted.')
        if name == 'list_files':
            return sorted(self.files)
        if name == 'submit_preview':
            changes = card_changes(args, self.card)
            validate(self.files)
            self.candidate = Candidate(MappingProxyType(dict(self.files)), MappingProxyType(changes))
            return 'Preview candidate validated. End the turn now.'
        path = args.get('path')
        path_parts(path)
        if Path(path).suffix not in TEXT:
            raise ValueError('Only text game assets may be read or edited by the builder.')
        if name == 'read_file':
            raw = self.files[path]
            offset = args.get('offset', 0)
            if type(offset) is not int or not 0 <= offset <= FILE:
                raise ValueError('Invalid read offset.')
            text = raw.decode()
            return {'text': text[offset:offset+18000], 'next': offset+18000 if len(text) > offset+18000 else None}
        if name == 'write_file':
            text = args.get('text')
            if not isinstance(text, str) or len(text) > 48000:
                raise ValueError('Write must contain at most 48,000 characters.')
            trial = {**self.files, path: text.encode()}
            validate(trial, entry=False)
            self.files = trial
            return 'Saved in this build only.'
        if name == 'delete_file':
            if path == 'index.html':
                raise ValueError('Replace index.html instead of deleting it.')
            del self.files[path]
            return 'Removed from this build only.'
        raise ValueError('Unknown builder action.')
