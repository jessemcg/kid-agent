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

from .metadata import card_changes, screen_commit_note
from . import cover, three

MIME = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.mjs': 'text/javascript',
        '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
        '.webp': 'image/webp', '.gif': 'image/gif', '.svg': 'image/svg+xml', '.wav': 'audio/wav',
        '.ogg': 'audio/ogg', '.mp3': 'audio/mpeg', '.wasm': 'application/wasm', '.woff2': 'font/woff2'}
TEXT = {'.html', '.css', '.js', '.mjs', '.json', '.svg'}
MIB = 1024 * 1024
COUNT, FILE, TOTAL = 1000, 100 * MIB, 250 * MIB
MAX_PARTS = 12
PART = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}\Z')
RESERVED = {'project.json', 'pack.json', 'settings.json', 'package.json', 'license', 'notice', 'copying', 'upstream'}
IMPORT_CREDITS = 'import-credits.json'  # Valid playable data, never a worker write target.
DIR = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC


def path_parts(name, *, directory=False):
    parts = name.split('/') if isinstance(name, str) else []
    if not parts or len(parts) > MAX_PARTS or len(name) > 400 or any(not PART.fullmatch(p) or p.lower().split('.')[0] in RESERVED or p.lower() in RESERVED for p in parts):
        raise ValueError('That path is not allowed in a game.')
    if not directory and PurePosixPath(name).suffix not in MIME:
        raise ValueError('That file type is not allowed in a game.')
    return parts


def size_error(name, size):
    return f'{name} is too large: {size:,} bytes (limit: {FILE // MIB} MiB).'


def file_page(files, offset=0):
    # Keep even maximum-length paths well below the bridge frame limit.
    if type(offset) is not int or not 0 <= offset <= COUNT:
        raise ValueError('Invalid file offset.')
    names = sorted(files)
    if len(names) <= 100 and not offset:
        return names
    end = offset + 100
    return dict(files=names[offset:end], total=len(names), next=end if end < len(names) else None)


def validate_bytes(name, raw):
    if len(raw) > FILE:
        raise ValueError(size_error(name, len(raw)))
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
# Recognize ordinary static declarations with literal specifiers. Skip comments
# and strings (including template text); dynamic import isn't a bundle request.
# This is a local-reference check, not a JS parser or the player security boundary.
JS_COMMENT = r'//[^\r\n]*|/\*[\s\S]*?(?:\*/|\Z)'
JS_GAP = rf'(?:\s++|{JS_COMMENT})*+'
JS_IDENT = r'[\w$]+'
JS_BINDINGS = rf'\{{[^{{}};]*\}}|\*(?:{JS_GAP}\bas\b{JS_GAP}{JS_IDENT})?'
JS_FROM = rf'(?:(?:{JS_IDENT}{JS_GAP},\s*)?(?:{JS_BINDINGS})|{JS_IDENT}){JS_GAP}\bfrom\b{JS_GAP}'
JS_TOKENS = re.compile(rf'''(?x)
    {JS_COMMENT}
    | (?<![\w$.])(?P<kind>import|export)\b{JS_GAP}(?:{JS_FROM})?
      (?P<quote>['"])(?P<ref>[^'"\\\r\n]+)(?P=quote)
    | "(?:[^"\\]++|\\[\s\S])*+" | '(?:[^'\\]++|\\[\s\S])*+' | `(?:[^`\\]++|\\[\s\S])*+`
''')


def static_references(text):
    for match in JS_TOKENS.finditer(text):
        if match['kind']:
            yield match['kind'], match['ref']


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
                source = raw.decode()
                references = CSS_URL.findall(source) if ext == '.css' else (ref for _, ref in static_references(source))
                for reference in references:
                    if ext != '.css' or not reference.startswith('#'):
                        local_reference(files, name, reference)


def revision_stamp(root):
    """Cheap no-link inventory for sync polling; never used to authorize an action."""
    return _walk(root, stamp=True)


def snapshot(root, *, entry=True):
    files = _walk(root)
    validate(files, entry=entry)
    return files


def _walk(root, *, stamp=False):
    files = {}
    total = nodes = 0

    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_ctime_ns, st.st_mtime_ns)

    def walk(fd, prefix):
        nonlocal total, nodes
        if stamp:
            files[prefix] = identity(os.fstat(fd))
        with os.scandir(fd) as scan:
            for child in scan:
                nodes += 1
                if nodes > COUNT * MAX_PARTS:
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
                if stamp:
                    st = child.stat(follow_symlinks=False)
                    total += st.st_size
                    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > FILE or total > TOTAL:
                        raise ValueError('Game files must be small regular files, not links or devices.')
                    files[name] = identity(st)
                    continue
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
    commit_note: str | None = None


def suggested_note(candidate, base):
    if candidate.commit_note:
        return candidate.commit_note
    if 'controls' in candidate.card_changes:
        return 'Changed the controls'
    if base is not None and candidate.files.get(cover.PATH) != base.get(cover.PATH):
        return 'Updated the cover art'
    return 'Updated the game'


class FileBroker:
    """The model sees only this bounded in-memory overlay for a single staging job."""
    def __init__(self, files, *, card=None, first_build=False, playtest=None, note_exclude=()):
        self.playtest = playtest
        self.note_exclude = tuple(note_exclude)
        self.needs_cover_attempt = first_build and cover.PATH not in files
        self.files = dict(files)
        self.owns_three = three.MODULE in files and (three.CORE in files or three.requested(files, static_references))
        self.card = None if card is None else dict(card)
        self.candidate = self.preview_error = None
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
            return file_page(self.files, args.get('offset', 0))
        if name == 'open_playtest' and self.playtest:
            files = three.attach(self.files, self.owns_three, static_references)
            validate(files)
            return self.playtest(files)
        if name == 'set_cover':
            self.needs_cover_attempt = False
            trial = {**self.files, cover.PATH: cover.render(args.get('svg'))}
            validate(trial, entry=False)
            self.files = trial
            return 'Cover illustration staged.'
        if name == 'submit_preview':
            if self.needs_cover_attempt:
                raise ValueError('Draw this new game’s library illustration with set_cover before submitting.')
            files = self.files
            try:
                changes = card_changes({key: value for key, value in args.items() if key != 'commit_note'}, self.card)
                files = three.attach(files, self.owns_three, static_references)
                validate(files)
            except ValueError as exc:
                self.preview_error = str(exc)
                if files is not self.files:
                    self.preview_error = f'With the offline Three.js files included: {exc}'
                    raise ValueError(self.preview_error) from exc
                raise
            self.preview_error = None
            note = screen_commit_note(args.get('commit_note'), exclude=self.note_exclude)
            self.candidate = Candidate(MappingProxyType(dict(files)), MappingProxyType(changes), note)
            return 'Preview candidate validated. End the turn now.'
        path = args.get('path')
        path_parts(path)
        if name != 'read_file' and path.split('/')[0].casefold() == IMPORT_CREDITS:
            raise ValueError('Import credits are maintained by Kid Agent.')
        if Path(path).suffix not in TEXT:
            raise ValueError('Only text game assets may be read or edited by the builder.')
        if name == 'read_file':
            raw = self.files[path]
            offset = args.get('offset', 0)
            if type(offset) is not int or not 0 <= offset <= FILE:
                raise ValueError('Invalid read offset.')
            text = raw.decode()
            return {'text': text[offset:offset+18000], 'next': offset+18000 if len(text) > offset+18000 else None}
        if name in ('write_file', 'replace_text'):
            if name == 'replace_text':
                old, new = args.get('old_text'), args.get('new_text')
                if not isinstance(old, str) or not 1 <= len(old) <= 8000 or not isinstance(new, str) or len(new) > 8000:
                    raise ValueError('Use a nonempty match and at most 8,000 characters per replacement argument.')
                before = self.files[path].decode()
                start = before.find(old)
                if start < 0 or before.find(old, start + 1) >= 0:
                    raise ValueError('The old text must match exactly once in the staged file.')
                text = before[:start] + new + before[start + len(old):]
            else:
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
