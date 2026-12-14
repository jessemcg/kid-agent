"""Project owners, immutable publication, and explicit revision selection."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from types import MappingProxyType
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
import unicodedata
from uuid import uuid4

from ..agent.limits import SUBMIT_LIMIT, check_submit, utf16_units
from ..paths import (
    MANIFEST_LIMIT, RESOURCES, atomic, atomic_new, data, encode, existing_private_dir, games_folder,
    manifest, private_dir, rename_new as _rename_new, rename_path_new, same_entry, sync_dir,
)
from .cover import PATH as COVER
from . import history
from .files import DIR, IMPORT_CREDITS, fingerprint, materialize, revision_stamp, snapshot, validate
from .ideas import SLOTS, choose as choose_ideas, from_manifest
from .metadata import (
    BUILD_BRIEF_LIMIT, CARD_LIMITS, FIRST_COMMIT, PLAN_SUMMARY_LIMITS, card_changes, commit_message, plain, single_line,
)

ID = re.compile(r'[0-9a-f]{32}\Z')
SNAKE_ID = '4149b89d9bf75defa39b9b8de405998f'
SNAKE_MARKER = '.snake-initialized.json'
LIBRARY_MARKER = '.kid-agent-library.json'
WAITING = 'Game files aren’t ready yet. Waiting for sync.'
CONFLICT = 'Conflicting or unexpected game files. Ask a parent to check Dropbox on both copies before editing.'


class LibraryError(ValueError):
    """The selected folder itself is not available for game operations."""


def private_folder(path):
    """The default library, unlike a parent-selected one, stays private."""
    existing_private_dir(path)
    if path.stat().st_mode & 0o700 != 0o700:
        raise PermissionError(f'Owner read, write and search access is required: {path}')
    return games_folder(path)


def library_marker(root):
    row = manifest(root / LIBRARY_MARKER, 512)
    identity = row.get('id')
    if row.keys() != {'schema', 'id'} or not isinstance(identity, str) or not ID.fullmatch(identity):
        raise ValueError('Invalid Kid Agent library identity marker.')
    return identity


def library_entries(root):
    projects, extras = [], []
    for entry in root.iterdir():
        name = entry.name
        if ID.fullmatch(name):
            projects.append(name)
        elif (name in {LIBRARY_MARKER, SNAKE_MARKER, '.library-lock'} or re.fullmatch(r'\.write-[a-z0-9_]{8}', name)):
            if entry.is_symlink() or not entry.is_file():
                extras.append(name)
        elif not (re.fullmatch(r'\.new-[a-z0-9_]{8}', name) and not entry.is_symlink() and entry.is_dir()):
            extras.append(name)
    return projects, extras


def _check_not_managed(root):
    for folder in (root, *root.parents):
        # Check only direct paths, not the contents of unrelated directories.
        present = lambda name: os.path.lexists(folder / name)
        if ((ID.fullmatch(folder.name) and (present('project.json') or present('revisions')
                                             or present(history.REPO)))
                or (present('project.json') and (present('revisions') or present(history.REPO)))
                or present(history.JOURNAL)
                or (ID.fullmatch(folder.name) and folder.parent.name == 'revisions')
                or folder.name == history.REPO
                or re.fullmatch(r'\.history-[0-9a-f]{32}|\.new-(?:revision-)?[a-z0-9_]{8}', folder.name)
                or (folder != root and (present(LIBRARY_MARKER) or present(SNAKE_MARKER)))):
            raise LibraryError('Choose the Games folder, not a saved game or a folder inside it.')


@dataclass(frozen=True)
class LibraryChoice:
    root: Path
    inode: tuple[int, int]
    identity: str = ''
    setup: str = ''

    def open(self):
        identity = self.identity
        fd = os.open(self.root, DIR)
        try:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) != self.inode:
                raise LibraryError('The chosen folder was replaced. Choose it again.')
            if self.setup:
                # The open directory is a local-only initializer lock. Do not
                # write anything until the confirmed inspection still matches.
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if GameCatalog.inspect(self.root) != self:
                    raise LibraryError('The folder changed. Choose it again or wait for Dropbox to sync.')
                identity = uuid4().hex
                atomic_new(fd, LIBRARY_MARKER, encode({'schema': 1, 'id': identity}))
        finally:
            os.close(fd)
        catalog = GameCatalog(self.root, identity=identity)
        catalog.check_root()
        return catalog
# Identify only the exact pre-library draft copies. Pong's source is no longer bundled.
LEGACY_SAMPLES = {
    'snake': ('Snake', 'ff00b4b49669ad3dec890306d348adc4', '728aa4da4835c0d321a22ea4ccbe588a8c28c418',
              '808a2772e668cd9fc5d837317417c4da0c0bc67a303b664c14a2959d2ffa7746',
              '9b0689f12c146b055e2d9dae393dc6e8ff195950459480fda74931dcfd6604b6'),
    'pong': ('Pong', '81b59eecf70da93af396f963596dfdc5', 'e802bb2019453a4c6a8fb87a2cc8ef6d261615d7',
             'ae620fd0795cb786138287aa9c1e1eb7cc8235cebaf7b714ca15fbac320fdc53',
             '3b180292e3f124796d17975a55ccf052f11dafd3c49b4b05ea24e03737adcb67'),
}
BLANK = {'index.html': b'''<!doctype html><html><head><meta charset="utf-8"><title>My game</title>
<link rel="stylesheet" href="style.css"></head><body>
<main><h1>Your game starts here</h1><p>What should happen when you press Space?</p></main>
<script type="module" src="game.js"></script></body></html>''',
         'style.css': b'body { background: #182335; color: white; font: 1.25em system-ui; text-align: center; margin: 12vh 1em; }\n',
         'game.js': b'// Add your game rules here.\n'}


@dataclass(frozen=True)
class Game:
    id: str
    title: str
    controls: str
    goal: str
    files: Path
    cover: str = COVER
    revision: str = ''
    kept: bool = False
    ideas: tuple[str, ...] = ()
    library: str = ''


@dataclass(frozen=True)
class Plan:
    title: str
    goal: str
    controls: str
    check: str
    changes: str
    build_brief: str

    def __post_init__(self):
        for field, limit in PLAN_SUMMARY_LIMITS.items():
            single_line(getattr(self, field), limit, field)
        brief = self.build_brief
        if (not isinstance(brief, str) or not brief.strip()
                or any(unicodedata.category(c) in ('Cc', 'Cs') and c not in '\r\n\t' for c in brief)
                or utf16_units(brief) > BUILD_BRIEF_LIMIT):
            raise ValueError('The builder brief must be nonempty plain text, at most 16,000 UTF-16 units.')

    def summary_text(self):
        return f'{self.title}\nGoal: {self.goal}\nControls: {self.controls}\nHow to tell it works: {self.check}\nChanges: {self.changes}'

    def worker_text(self):
        return f'{self.summary_text()}\n\nBuilder details:\n{self.build_brief}'


@dataclass(frozen=True)
class DirectChange:
    instruction: str

    def __post_init__(self):
        instruction = self.instruction.strip() if isinstance(self.instruction, str) else ''
        if not 1 <= len(instruction) <= 6000:
            raise ValueError('Write a change of 1–6,000 characters.')
        if any(c != '\n' and unicodedata.category(c) in ('Cc', 'Cs') for c in instruction):
            raise ValueError('Use plain text and new lines, without tabs or other control characters.')
        object.__setattr__(self, 'instruction', instruction)

    def worker_text(self):
        return self.instruction


@dataclass(frozen=True)
class PreviewChange:
    """One link, not a chain of retained workspaces or conversations."""
    original: Plan | DirectChange
    predecessor: str
    preview_digest: str
    preview_card: tuple[tuple[str, str], ...]
    previous: str
    instruction: str

    @classmethod
    def follow(cls, approval, candidate, instruction):
        request = approval.request
        original = request.original if isinstance(request, cls) else request
        previous = request.instruction if isinstance(request, cls) else ''
        card = (dict(approval.base_card) | candidate.card_changes if approval.card else
                {key: getattr(request, key) for key in CARD_LIMITS})
        return cls(original, approval.digest, fingerprint(candidate.files), tuple(card.items()), previous, instruction)

    def __post_init__(self):
        object.__setattr__(self, 'instruction', DirectChange(self.instruction).instruction)

    def worker_text(self):
        original = (self.original.summary_text() if isinstance(self.original, Plan) else self.original.instruction)
        card = '\n'.join(f'{key}: {value}' for key, value in self.preview_card)
        intro = ('Inspect the staged preview, not the saved game. Preserve unrelated changes. '
                 'For a reported failure, try a different approach and test the reported steps when possible.\n'
                 f'Current Play card:\n{card}\nOriginal request or plan: ')
        middle = '\nPrevious feedback: '
        latest = f'\nLatest feedback (act on this):\n{self.instruction}'
        room = SUBMIT_LIMIT - utf16_units(intro + middle + latest)
        previous = self.previous or '(none)'
        marker = '… [excerpt]'

        def excerpt(value, budget):
            if utf16_units(value) <= budget:
                return value
            if budget <= utf16_units(marker):
                raise ValueError('Please shorten your change so it fits with the preview details.')
            raw = value.encode('utf-16-le')[:2 * (budget - utf16_units(marker))]
            return raw.decode('utf-16-le', errors='ignore') + marker

        first = excerpt(original, max(room // 2, room - utf16_units(previous)))
        return intro + first + middle + excerpt(previous, room - utf16_units(first)) + latest

    def result(self, candidate, base_card):
        current = dict(self.preview_card)
        final = current | candidate.card_changes
        if final == current and fingerprint(candidate.files) == self.preview_digest:
            raise NothingChanged('The builder returned the same preview.')
        changes = card_changes(final, dict(base_card))
        return replace(candidate, card_changes=MappingProxyType(changes))


@dataclass(frozen=True)
class Approval:
    project: str
    revision: str
    base_digest: str
    model: str
    request: Plan | DirectChange | PreviewChange
    digest: str
    card: tuple[tuple[str, str], ...] = ()
    base_card: tuple[tuple[str, str], ...] = ()

    @property
    def worker_text(self):
        return self.request.worker_text()

    @classmethod
    def bind(cls, game, files, model, request):
        worker_text = request.worker_text()
        check_submit(worker_text, plan_message=isinstance(request, Plan))
        base = fingerprint(files)
        base_card = tuple((field, getattr(game, field)) for field in CARD_LIMITS)
        fields = [game.id, game.revision, base, model, worker_text, game.kept, base_card]
        if game.library:
            fields.append(game.library)
        card = ()
        if isinstance(request, (DirectChange, PreviewChange)):
            if not game.kept:
                raise ValueError('Save the game before making a direct change.')
            card = base_card
            fields.append('direct-change')
            if isinstance(request, PreviewChange):
                fields.extend(['preview-change', asdict(request)])
        return cls(game.id, game.revision, base, model, request, sha256(encode(fields)).hexdigest(), card, base_card)


class StaleBase(ValueError):
    pass


class StaleImport(LibraryError, StaleBase):
    pass


@dataclass(frozen=True)
class FirstSave:
    game: Game
    history_pending: bool = False


class NothingChanged(ValueError):
    def __init__(self, message='Nothing changed.'):
        super().__init__(message)


def _legacy_provenance(name):
    _, gist, revision, digest, _ = LEGACY_SAMPLES[name]
    return {'starter': name, 'upstream': f'https://gist.github.com/straker/{gist}',
            'revision': revision, 'sha256': digest, 'license': 'CC0-1.0'}


def _snake_sample():
    folder = RESOURCES / 'starters' / 'snake'
    pack = manifest(folder / 'pack.json')
    credit = _legacy_provenance('snake')
    files = snapshot(folder / 'files')
    if (pack.get('id') != 'snake' or pack.get('thumbnail') != COVER
            or any(pack.get(k) != credit[k] for k in ('upstream', 'revision', 'sha256', 'license'))
            or fingerprint(files) != LEGACY_SAMPLES['snake'][-1]):
        raise ValueError('Snake sample files or provenance do not match the reviewed bundle.')
    with (folder / 'UPSTREAM.txt').open('rb') as stream:
        notice = stream.read(8193)
    if len(notice) > 8192 or not all(credit[k].encode() in notice for k in ('upstream', 'revision', 'sha256', 'license')):
        raise ValueError('Snake sample credit is missing or invalid.')
    row = {'title': 'Snake', 'goal': plain(pack.get('goal'), 240, 'goal'),
           'controls': plain(pack.get('controls'), 240, 'controls'), 'kept': True}
    return row, files, credit, notice


def check_sample():
    """Verify distribution resources without opening or initializing a library."""
    _snake_sample()


@contextmanager
def _file_lock(folder, name, *, wait=False, shared=False):
    parent = os.open(folder, DIR)
    try:
        fd = os.open(name, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_RDWR,
                     0o600, dir_fd=parent)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or (
                    not shared and (st.st_uid != os.getuid() or st.st_mode & 0o077)):
                raise ValueError('Invalid library lock file.')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError as exc:
                raise BlockingIOError('This game is busy. Try again when it is ready.') from exc
            if not os.path.samestat(os.fstat(parent), folder.lstat()):
                raise ValueError('The game folder changed.')
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(parent)


@contextmanager
def _scratch(root, prefix):
    path = Path(tempfile.mkdtemp(dir=root, prefix=prefix))
    fd = os.open(path, DIR)
    owned = None
    try:
        owned = os.fstat(fd)
        yield path
    finally:
        try:
            if same_entry(path, owned):
                shutil.rmtree(path, ignore_errors=True)
        finally:
            os.close(fd)


@dataclass(frozen=True)
class ImportDestination:
    root: Path
    scope: str
    identity: str
    inode: tuple[int, int] | None


class GameCatalog:
    def __init__(self, root=None, *, identity=''):
        self.root = Path(root) if root is not None else data() / 'projects'
        self.identity = identity
        self.scope = uuid4().hex if identity else ''
        self._scan_cache = {}

    @property
    def shared(self):
        return bool(self.identity)

    @classmethod
    def inspect(cls, root):
        """Read-only inspection for an explicit Parent settings selection."""
        root = games_folder(Path(root).resolve(strict=True))
        _check_not_managed(root)
        st = root.stat()
        inode = (st.st_dev, st.st_ino)
        entries = {p.name: p for p in root.iterdir()}
        if not entries.keys() & {LIBRARY_MARKER, SNAKE_MARKER}:
            if any(name == '.library-lock' or name.startswith(('.kid-agent-library', '.snake-initialized'))
                   or re.fullmatch(r'\.(?:new|write)-[a-z0-9_]{8}', name)
                   or ID.fullmatch(name) and (p.is_dir() or p.is_symlink())
                   for name, p in entries.items()):
                raise LibraryError(WAITING)
            return LibraryChoice(root, inode, setup='new')
        # A marked library may be syncing. Play reports errors per game;
        # an incomplete project must not prevent selecting the whole folder.
        if LIBRARY_MARKER in entries:
            return LibraryChoice(root, inode, library_marker(root))
        try:
            cls._check_legacy(root, entries)
        except (FileNotFoundError, NotADirectoryError) as exc:
            raise LibraryError(WAITING) from exc
        return LibraryChoice(root, inode, setup='legacy')

    @classmethod
    def _check_legacy(cls, root, entries):
        keys, _ = library_entries(root)
        if SNAKE_MARKER in entries and manifest(root / SNAKE_MARKER, 512) != {'schema': 1, 'id': SNAKE_ID}:
            raise ValueError(f'Invalid Snake initialization marker: {root}')
        if '.library-lock' in entries:
            st = (root / '.library-lock').lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise ValueError(f'Invalid library lock: {root}')
        # No marker exists yet. Validate descendants with the shared policy;
        # _read(extras=()) operates on this already-inspected root.
        catalog = cls(root, identity='legacy-inspection')
        for key in keys:
            project = games_folder(root / key)
            revisions = project / 'revisions'
            games_folder(revisions)
            for child in revisions.iterdir():
                games_folder(child)
                revision_stamp(child)
            repo = project / history.REPO
            if os.path.lexists(repo):
                history.check_folders(repo, games_folder)
            path, m = catalog._read(key, extras=())
            for child in path.iterdir():
                if child.name.startswith(('.history-', '.new-revision-', '.write-')):
                    raise ValueError(f'Finish the pending game operation before sharing: {path}')
            if {child.name for child in revisions.iterdir()} != m['revisions'].keys():
                raise LibraryError(f'{WAITING}\nIncomplete retained revisions: {path}')
            for rev, row in m['revisions'].items():
                history.card_fields(row)
                snapshot(revisions / rev)
            if os.path.lexists(path / history.JOURNAL):
                raise ValueError(f'Finish the pending history operation before sharing: {path}')
            catalog._history(path, m, recover=False, complete=True)

    def check_root(self):
        if not self.shared:
            return existing_private_dir(self.root)
        try:
            root = games_folder(self.root)
            if library_marker(root) != self.identity:
                raise ValueError('The library identity changed.')
            return root
        except (OSError, ValueError) as exc:
            raise LibraryError(f'Games folder unavailable: {self.root}\n{exc}') from exc

    def _make_root(self):
        if self.shared:
            return self.check_root()
        if self.root.absolute() != self.root.resolve():
            raise ValueError('The project library must not use a linked path.')
        return existing_private_dir(private_dir(self.root))

    def _complete_seed(self):
        atomic(self.root / SNAKE_MARKER, encode({'schema': 1, 'id': SNAKE_ID}))

    def _initialize(self):
        root = self._make_root()
        with _file_lock(root, '.library-lock', wait=True):
            try:
                marked = manifest(root / SNAKE_MARKER)
            except FileNotFoundError:
                # Publication precedes the marker. Recover that interruption without
                # replacing the reserved directory, even if it isn't readable now.
                if not os.path.lexists(root / SNAKE_ID):
                    row, files, provenance, notice = _snake_sample()
                    self._publish(SNAKE_ID, row, files, provenance, notice)
                self._complete_seed()
            else:
                if marked.get('id') != SNAKE_ID:
                    raise ValueError('Invalid Snake initialization marker.')

    def directory(self, key):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise ValueError('Invalid project ID.')
        return self._directory(key)

    def _directory(self, key, extras=None):
        if extras is None:
            self.check_root()
        if self.shared:
            if extras is None:
                extras = library_entries(self.root)[1]
            if any(name.startswith(key) for name in extras):
                raise ValueError(CONFLICT)
            return games_folder(self.root / key)
        return existing_private_dir(self.root / key)

    @staticmethod
    def _project_entries(path):
        allowed = {'project.json', 'revisions', '.lock', 'UPSTREAM.txt', history.REPO, history.JOURNAL}
        for child in path.iterdir():
            if (child.name not in allowed and not re.fullmatch(
                    r'\.write-[a-z0-9_]{8}|\.new-revision-[a-z0-9_]{8}|\.history-[0-9a-f]{32}', child.name)):
                raise ValueError(f'{CONFLICT} ({path})')
            if child.is_symlink():
                raise ValueError(f'Linked game path: {child}')
            if child.name == '.lock':
                st = child.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    raise ValueError(f'Game lock must be a regular file without links: {child}')
        revisions = path / 'revisions'
        if os.path.lexists(revisions):
            for child in games_folder(revisions).iterdir():
                if not ID.fullmatch(child.name) or child.is_symlink():
                    raise ValueError(f'{CONFLICT} ({revisions})')

    def _read(self, key, *, extras=None):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise ValueError('Invalid project ID.')
        path = self._directory(key, extras)
        if self.shared:
            self._project_entries(path)
        m = manifest(path / 'project.json')
        revisions, current = m.get('revisions'), m.get('current')
        if (m.get('id') != key or not isinstance(revisions, dict) or not isinstance(current, str)
                or current not in revisions):
            raise ValueError('Invalid project manifest.')
        for rev, row in revisions.items():
            if not ID.fullmatch(rev) or not isinstance(row, dict) or type(row.get('kept')) is not bool:
                raise ValueError('Invalid project revision.')
        return path, m

    def _game(self, path, m):
        rev = m['current']
        details = m['revisions'][rev]
        files = path / 'revisions' / rev
        raw_title = details.get('title')
        title = plain(raw_title, 70, 'title')
        provenance = m.get('provenance')
        if not details['kept'] and len(m['revisions']) == 1 and isinstance(provenance, dict):
            for name, (friendly, _, _, _, digest) in LEGACY_SAMPLES.items():
                if raw_title == f'Basic {friendly} Remix' and provenance == _legacy_provenance(name):
                    try:
                        if fingerprint(snapshot(files)) == digest:
                            title = friendly
                    except (OSError, ValueError):
                        pass  # A missing or changed source isn't an untouched sample.
                    break
        card = dict(title=title, controls=plain(details.get('controls'), 240, 'controls'),
                    goal=plain(details.get('goal'), 240, 'goal'))
        labels = choose_ideas(card, from_manifest(m.get('ideas'), rev)) if details['kept'] else {}
        return Game(m['id'], files=files, revision=rev, kept=details['kept'], library=self.scope,
                    ideas=tuple(labels[slot] for slot in SLOTS if slot in labels), **card)

    def read(self, key):
        path, m = self._read(key)
        return self._game(path, m), m

    def scan(self):
        """Read-only view of a custom library. Cache only current revision validation."""
        root = self.check_root()
        keys, extras = library_entries(root)
        extras = [name for name in extras if re.match(r'[0-9a-f]{32}', name)]
        games, problems, art, cache = [], {}, {}, {}
        for key in sorted(set(keys) | {name[:32] for name in extras}):
            try:
                path, m = self._read(key, extras=extras)
                game = self._game(path, m)
                games_folder(game.files)
                stamp = revision_stamp(game.files)
                previous = self._scan_cache.get(key)
                if previous and previous[:2] == (game.revision, stamp):
                    digest = previous[2]
                else:
                    cover = snapshot(game.files).get(game.cover)
                    if revision_stamp(game.files) != stamp:
                        raise ValueError('Files changed during the scan.')
                    digest = sha256(cover).digest() if cover is not None else None
                cache[key] = (game.revision, stamp, digest)
                art[key] = digest
                games.append(game)
            except LibraryError:
                raise
            except (OSError, ValueError, KeyError, TypeError) as exc:
                problems[key] = f'{WAITING} ({key[:8]})\n{exc}'
        self.check_root()
        self._scan_cache = cache
        return sorted(games, key=lambda g: (g.title.casefold(), g.id)), problems, art

    def projects(self, kept_only=False):
        if self.shared:
            try:
                games, problems, _ = self.scan()
                return [game for game in games if not kept_only or game.kept], list(problems.values())
            except LibraryError as exc:
                return [], [str(exc)]
        errors = []
        games = []
        try:
            self._initialize()
        except (ValueError, OSError, KeyError, TypeError):
            errors.append('Could not add the Snake example.')
        try:
            children = sorted(existing_private_dir(self.root).iterdir())
        except (ValueError, OSError):
            return games, errors + ['Could not open the game collection.']
        for p in children:
            if not ID.fullmatch(p.name):
                continue
            try:
                g, _ = self.read(p.name)
                if not kept_only or g.kept:
                    games.append(g)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                errors.append(f'Could not open project {p.name[:8]}: {exc}')
        return sorted(games, key=lambda g: (g.title.casefold(), g.id)), errors

    def create(self, title='My new game'):
        row = {'title': single_line(title, 70, 'title'), 'controls': 'Not decided yet.',
               'goal': 'Make up a goal.', 'kept': False}
        self._make_root()
        key = uuid4().hex
        while key == SNAKE_ID or os.path.lexists(self.root / key):
            key = uuid4().hex
        return self._publish(key, row, BLANK, {'blank': True})

    def import_destination(self):
        # No library creation or sample initialization during an import or Try.
        if self.root.absolute() != self.root.resolve():
            raise LibraryError('The game library must not use a linked path.')
        try:
            st = self.check_root().stat()
            inode = (st.st_dev, st.st_ino)
        except FileNotFoundError:
            if self.shared:
                raise
            inode = None  # The ordinary default folder may not exist yet.
        return ImportDestination(self.root, self.scope, self.identity, inode)

    def save_import(self, key, destination, preview, *, model, thinking):
        if not isinstance(key, str) or not ID.fullmatch(key) or key == SNAKE_ID:
            raise ValueError('Invalid import project ID.')
        current = self.import_destination()
        if (current.root, current.scope, current.identity) != (destination.root, destination.scope, destination.identity) or (
                destination.inode is not None and current.inode != destination.inode):
            raise StaleImport('The selected library changed. Reopen it before importing again.')
        files = preview.candidate.files
        credits = preview.credits
        if files.get(IMPORT_CREDITS) != credits.data() or COVER not in files:
            raise ValueError('Import files, cover or credits are incomplete.')
        validate(files)
        card = history.card_fields(preview.candidate.card_changes)
        digest = fingerprint(files)
        provenance = dict(source=credits.source, commit=credits.commit, license=credits.license,
                          credits=sha256(files[IMPORT_CREDITS]).hexdigest(), builder=model, thinking=thinking)
        receipt = sha256(encode([key, card, digest, provenance])).hexdigest()
        # The approved import has settled. Never create a custom library here.
        root = self._make_root()

        def existing():
            with self._lock(key) as (path, m):
                game = self._game(path, m)
                if (m.get('import_receipt') != receipt or len(m['revisions']) != 1 or not game.kept
                        or history.card_fields(m['revisions'][game.revision]) != card
                        or fingerprint(snapshot(game.files)) != digest):
                    raise StaleImport('This import ID is already in use. Nothing was overwritten.')
                return self._first_result(path, m, files, card)
        root_fd = os.open(root, DIR)
        tmp = temp_inode = None
        try:
            opened = os.fstat(root_fd)
            inode = (opened.st_dev, opened.st_ino)
            if ((destination.inode is not None and destination.inode != inode) or
                    self.import_destination().inode != inode):
                raise StaleImport('The games folder was replaced. Nothing was saved.')
            if os.path.lexists(root / key):
                return existing()  # Never stage another revision after publication.
            tmp = Path(tempfile.mkdtemp(dir=root, prefix='.new-'))
            temp_stat = tmp.stat()
            temp_inode = (temp_stat.st_dev, temp_stat.st_ino)
            rev = uuid4().hex
            revisions = private_dir(tmp / 'revisions')
            materialize(revisions / rev, files)
            sync_dir(revisions)
            atomic(tmp / 'UPSTREAM.txt', credits.upstream())
            repo = history.Repository(tmp / history.REPO, create=True)
            oid = repo.commit(repo.tree(files, card), history.ZERO, rev, FIRST_COMMIT)
            repo.sync_objects()
            repo.transaction([f'create {history.MAIN} {oid}', f'create refs/tags/v1 {oid}'])
            row = {**card, 'kept': True}
            m = dict(schema=1, id=key, current=rev, provenance=provenance, git_history=True,
                     import_receipt=receipt, revisions={rev: row})
            atomic(tmp / 'project.json', encode(m))
            repo.contents(history.published(repo, m)[0][1])
            sync_dir(tmp)
            if self.import_destination().inode != inode or os.stat(tmp.name, dir_fd=root_fd, follow_symlinks=False).st_ino != temp_inode[1]:
                raise StaleImport('The games folder was replaced. Nothing was saved.')
            try:
                _rename_new(root_fd, tmp.name, root_fd, key)
                os.fsync(root_fd)
            except OSError:
                if self.import_destination().inode == inode and os.path.lexists(root / key):
                    return existing()
                raise
            return FirstSave(self._game(root / key, m))
        finally:
            try:
                if tmp and temp_inode:
                    state = tmp.lstat()
                    if (state.st_dev, state.st_ino) == temp_inode and stat.S_ISDIR(state.st_mode):
                        shutil.rmtree(tmp, ignore_errors=True)
            except FileNotFoundError:
                pass
            finally:
                os.close(root_fd)

    @staticmethod
    def _check_credits(m, files):
        record = m.get('provenance', {})
        if isinstance(record, dict) and 'credits' in record:
            raw = files.get(IMPORT_CREDITS)
            if raw is None or sha256(raw).hexdigest() != record['credits']:
                raise ValueError('The app-owned import credits changed. Restore the original credits in Files before editing.')

    def _publish(self, key, row, files, provenance, notice=None):
        rev = uuid4().hex
        with _scratch(self.root, '.new-') as tmp:
            revisions = private_dir(tmp / 'revisions')
            materialize(revisions / rev, files)
            sync_dir(revisions)
            if notice is not None:
                # Keep credit with the project, outside the files visible to the worker/player.
                atomic(tmp / 'UPSTREAM.txt', notice)
            m = {'schema': 1, 'id': key, 'current': rev, 'provenance': provenance, 'revisions': {rev: row}}
            atomic(tmp / 'project.json', encode(m))
            if self.shared:
                self.check_root()
            rename_path_new(tmp, self.root / key)
            sync_dir(self.root)
        return self.read(key)[0]

    @contextmanager
    def _lock(self, key):
        path, _ = self._read(key)
        with _file_lock(path, '.lock', shared=self.shared) as fd, history.inherit_lock(fd):
            yield self._read(key)

    @contextmanager
    def access(self, key, expected=None):
        """Validate an existing current revision for native Files, open or play."""
        with self._lock(key) as (path, m):
            if expected is not None and m['current'] != expected:
                raise ValueError('The saved game changed. Open it again to use the current version.')
            game = self._game(path, m)
            self._check_files(game)
            yield game

    def _check_files(self, game):
        check = games_folder if self.shared else existing_private_dir
        check(game.files.parent)
        check(game.files)
        if self.shared:
            revision_stamp(game.files)
            snapshot(game.files)

    def delete(self, key, expected, trash):
        # Serialize deletion of the reserved project with first-load recovery:
        # if publication succeeded but marking didn't, finish marking before Trash.
        if key == SNAKE_ID and not self.shared:
            self.directory(key)
            with _file_lock(self.root, '.library-lock', wait=True):
                self._delete(key, expected, trash)
        else:
            self._delete(key, expected, trash)

    def _delete(self, key, expected, trash):
        with self._lock(key) as (path, m):
            if m['current'] != expected:
                raise ValueError('The saved game changed. Refresh before deleting it.')
            game = self._game(path, m)
            if self.shared:
                self._check_files(game)
                self._history(path, m)
                self._recheck(key, m)
            if not self.shared and key == SNAKE_ID and not os.path.lexists(self.root / SNAKE_MARKER):
                self._complete_seed()
            trash(path)  # No permanent-delete fallback.

    def base(self, approved):
        with self._lock(approved.project) as (root, m):
            return self._check_base(approved, root, m)

    def _check_base(self, approved, root, m):
        message = 'The saved files or Play card changed. Reload the game before building again.'
        try:
            game = self._game(root, m)
            if self.shared:
                revision_stamp(game.files)
            files = snapshot(game.files)
            self._check_credits(m, files)
            current = Approval.bind(game, files, approved.model, approved.request)
        except (ValueError, OSError) as exc:
            raise StaleBase(message) from exc
        if current != approved:
            raise StaleBase(message)
        return files

    def _history(self, root, m, *, recover=True, complete=False):
        if recover and not self.shared:
            history.recover(root, m)
        elif (os.path.lexists(root / history.JOURNAL) or
              any(p.name.startswith('.history-') for p in root.iterdir())):
            raise history.HistoryError('Time machine has a pending transaction. Wait for Dropbox to sync. '
                                       'If it persists, ask a parent to check the original copy; no recovery was attempted.')
        if self.shared:
            # A retained revision is part of the same library even though Play
            # deliberately validates only the current snapshot.
            for rev in m['revisions']:
                try:
                    games_folder(root / 'revisions' / rev)
                except (OSError, ValueError) as exc:
                    raise history.HistoryError(f'A retained revision is unavailable. Wait for Dropbox to sync.\n{exc}') from exc
        if 'git_history' in m:
            if m['git_history'] is not True:
                raise history.damaged()
            try:
                if self.shared:
                    history.check_folders(root / history.REPO, games_folder)
                repo = history.Repository(root / history.REPO, shared=self.shared)
                commits, refs = history.published(repo, m)
                if complete or self.shared:
                    for commit in commits.values():
                        repo.contents(commit)  # Detect missing trees/blobs as well as commits.
            except (OSError, ValueError) as exc:
                if self.shared:
                    raise history.HistoryError(f'Time machine history is incomplete or conflicted. Wait for Dropbox to sync. '
                                               f'If it persists, ask a parent to check both copies.\n{exc}') from exc
                if isinstance(exc, FileNotFoundError):
                    raise history.damaged() from exc
                raise
            return repo, commits, refs
        if os.path.lexists(root / history.REPO):
            if self.shared:
                raise history.HistoryError('Unexpected Time machine history. Wait for Dropbox to sync, then ask a parent to check both copies if it persists.')
            raise history.damaged()
        if self.shared:
            for rev, row in m['revisions'].items():
                if row['kept']:
                    revision_stamp(root / 'revisions' / rev)
        return None, {}, {}

    def _publish_version(self, root, m, files, card, details, message, repo, commits, refs, check, *,
                         legacy_files, labels=None, tree=None):
        old, rev = m['current'], uuid4().hex
        check_dir = games_folder if self.shared else existing_private_dir
        revisions = check_dir(root / 'revisions')
        if os.path.lexists(revisions / rev):
            raise ValueError('A new revision could not be allocated. Try again.')
        updated = dict(m, git_history=True, current=rev,
                       revisions={**m['revisions'], rev: {**card, **details, 'kept': True, 'parent': old}})
        updated.pop('ideas', None)
        core = encode(updated)
        if len(core) > MANIFEST_LIMIT:
            raise ValueError('The project manifest exceeds its size limit.')
        if labels:
            updated['ideas'] = {'revision': rev, 'labels': labels}
        with_ideas = encode(updated)
        staged = repo is None
        stage = history.staging_path(root, rev)
        if staged and os.path.lexists(stage):
            raise history.damaged()
        written, owned = None, {}
        try:
            if staged:
                with _scratch(root, '.new-revision-') as scratch:
                    detached = scratch / history.REPO
                    repo, commits, refs = history.stage_import(root, detached, m, snake=m['id'] == SNAKE_ID,
                                                               overrides=legacy_files)
                    stage_stat = detached.lstat()
                    rename_path_new(detached, stage)
                    owned[stage] = stage_stat
                    repo.path = stage.absolute()
                    sync_dir(root)
            number = max(commits, default=0) + 1
            before = refs.get(history.MAIN, history.ZERO)
            after = repo.commit(tree or repo.tree(files, card), before, rev, message)
            repo.sync_objects()
            # Journal before the pin, so even interruption during pinning is recoverable.
            written = history.journal(root, old, rev, before, after, number, refs, staged)
            history.pin(repo, refs, before, after, number)
            with _scratch(root, '.new-revision-') as scratch:
                detached = scratch / rev
                materialize(detached, files)
                copy_stat = detached.lstat()
                rename_path_new(detached, revisions / rev)
                owned[revisions / rev] = copy_stat
                sync_dir(revisions)
            if repo.refs() != {**refs, history.PENDING: after}:
                raise history.damaged()
            check()
            if staged:
                # Settle both directory collisions before Play selects the new revision.
                # The journal can roll back a verified repository in either location.
                final = root / history.REPO
                rename_path_new(stage, final)
                owned[final] = owned.pop(stage)
                sync_dir(root)
            atomic(root / 'project.json', with_ideas if len(with_ideas) <= MANIFEST_LIMIT else core)
        except Exception:
            # Replacement can succeed even if its directory sync raises. Never ask for a second save
            # in that case, and never remove a selected (or unverifiable) revision.
            _, actual = self._read(m['id'])
            if actual['current'] != rev:
                try:
                    if os.path.lexists(root / history.JOURNAL):
                        if not self.shared or written is not None:
                            history.recover(root, actual, written=written if self.shared else None, owned=owned)
                    elif staged and same_entry(stage, owned.get(stage)):
                        shutil.rmtree(stage, ignore_errors=True)
                except (OSError, ValueError):
                    pass  # Retain the journal for a later retry, not a guessed rollback.
                raise
        # Play is published. A temporary Git failure must not make the UI retry the publication.
        _, actual = self._read(m['id'])
        try:
            if not self.shared or written is not None:
                history.recover(root, actual, written=written if self.shared else None)
        except (OSError, ValueError):
            pass  # Preserve incomplete transactions; a shared reader must never recover them.
        return self._game(root, actual)

    def _recheck(self, key, original):
        _, actual = self._read(key)
        if actual != original:
            raise StaleBase('The saved game changed. Reload the game files before continuing.')
        return actual

    def _first_result(self, root, m, files, card, *, recover=False):
        game = self._game(root, m)
        try:
            repo, commits, _ = self._history(root, m, recover=recover)
            if (set(commits) != {1} or commits[1].message != FIRST_COMMIT
                    or repo.contents(commits[1]) != (files, card)):
                raise history.damaged()
        except (ValueError, OSError):
            # The exact revision is already selected. Never republish it to fix Git.
            return FirstSave(game, history_pending=True)
        return FirstSave(game)

    def save_first(self, approved, candidate, *, ideas=None, idea_origin=None):
        """Publish only the approved first build, or verify that exact earlier save."""
        with self._lock(approved.project) as (root, m):
            if not isinstance(approved.request, Plan) or approved.card:
                raise ValueError('A first build needs an approved game plan.')
            files = candidate.files
            validate(files)
            card_changes(candidate.card_changes)  # Only the approved plan supplies these fields.
            if all(files.get(name) == value for name, value in BLANK.items()):
                raise NothingChanged('The builder left the blank game unchanged.')
            card = history.card_fields({field: getattr(approved.request, field) for field in CARD_LIMITS})
            receipt = sha256(encode([self.scope, approved.digest, card, fingerprint(files)])).hexdigest()

            def existing(actual):
                row = actual['revisions'][actual['current']]
                if (row.get('first_save') != receipt or row.get('parent') != approved.revision
                        or sum(r['kept'] for r in actual['revisions'].values()) != 1
                        or history.card_fields(row) != card
                        or snapshot(self._game(root, actual).files) != files):
                    raise StaleBase('The saved game changed. Reload the game files before continuing.')
                return self._first_result(root, actual, files, card, recover=True)

            if any(row['kept'] for row in m['revisions'].values()):
                return existing(m)
            base_files = self._check_base(approved, root, m)
            self._check_credits(m, files)
            repo, commits, refs = self._history(root, m)
            labels = choose_ideas(card, ideas, exclude=(approved.request.changes, approved.request.goal, idea_origin))

            def check():
                self._check_base(approved, root, self._recheck(approved.project, m))

            try:
                self._publish_version(root, m, files, card, {'approved_plan': approved.digest, 'first_save': receipt},
                                      FIRST_COMMIT, repo, commits, refs, check,
                                      legacy_files={m['current']: base_files}, labels=labels)
            except (OSError, ValueError):
                _, actual = self._read(approved.project)
                if actual['current'] == m['current']:
                    raise
                return existing(actual)
            return existing(self._read(approved.project)[1])

    def keep(self, approved, files, *, message=None, proposed=None, ideas=None, idea_origin=None):
        with self._lock(approved.project) as (root, m):
            base_files = self._check_base(approved, root, m)
            current = m['revisions'][m['current']]
            if approved.card:
                changes = card_changes({} if proposed is None else proposed, dict(approved.card))
                card = dict(approved.card) | changes
                details = {'approved_change': approved.digest}
            else:
                card_changes({} if proposed is None else proposed)  # Planned builds cannot override the plan.
                card = {field: getattr(approved.request, field) for field in CARD_LIMITS}
                details = {'approved_plan': approved.digest}
            card = history.card_fields(card)
            validate(files)
            self._check_credits(m, files)
            repo, commits, refs = self._history(root, m)
            if current['kept']:
                if repo:
                    tip = next(commit for commit in commits.values() if commit.revision == m['current'])
                    prior = repo.contents(tip)
                else:
                    prior = base_files, history.card_fields(current)
                if (files, card) == prior:
                    raise NothingChanged()
                note = commit_message(message)
            else:
                note = FIRST_COMMIT
            request = approved.request
            exclude = ((request.instruction,) if approved.card else (request.changes, request.goal, idea_origin))
            labels = choose_ideas(card, ideas, exclude=exclude)

            def check():
                self._check_base(approved, root, self._recheck(approved.project, m))

            return self._publish_version(root, m, files, card, {**details, 'playtest': 'manual'}, note,
                                         repo, commits, refs, check, legacy_files={m['current']: base_files}, labels=labels)

    def _version_review(self, root, m, expected):
        current = m['current']
        if current != expected:
            raise StaleBase('The saved game changed. Reload the game files and open Time machine again.')
        row = m['revisions'][current]
        if not row['kept']:
            raise ValueError('Save the game before opening Time machine.')
        current_files = root / 'revisions' / current
        if self.shared:
            revision_stamp(current_files)
        files = snapshot(current_files)
        card = history.card_fields(row)
        repo, commits, refs = self._history(root, m)
        if repo:
            entries = [history.Version(number, c.revision, c.message, c.revision == current)
                       for number, c in commits.items()]
            binding = refs
        else:
            entries = [history.Version(number, rev, history.legacy_message(number, snake=m['id'] == SNAKE_ID), rev == current)
                       for number, (rev, _) in enumerate(history.legacy_order(m['revisions']), 1)]
            binding = [(v.revision, m['revisions'][v.revision]) for v in entries]
        base_digest = fingerprint(files)
        receipt = sha256(encode([self.scope, m['id'], current, base_digest, card, binding])).hexdigest()
        return history.Versions(tuple(reversed(entries)), receipt, base_digest, tuple(card.items())), files, card, repo, commits, refs

    def versions(self, game_id, expected_revision):
        with self._lock(game_id) as (root, m):
            return self._version_review(root, m, expected_revision)[0]

    def restore(self, key, current, number, *, receipt):
        if type(number) is not int or number < 1:
            raise ValueError('That retained version is not available.')
        with self._lock(key) as (root, m):
            reviewed, base_files, base_card, repo, commits, refs = self._version_review(root, m, current)
            if reviewed.receipt != receipt:
                raise StaleBase('The saved files or Play card changed. Reload and open Time machine again.')
            version = next((v for v in reviewed.entries if v.number == number), None)
            if version is None:
                raise ValueError('That retained version is not available.')
            tree = None
            if repo:
                tip = next(c for c in commits.values() if c.revision == current)
                if repo.contents(tip) != (base_files, base_card):
                    raise ValueError('The saved files or Play card have uncommitted edits. Keep them through Create before bringing back a version.')
                target = commits[version.number]
                files, card = repo.contents(target)
                tree = target.tree
            else:
                folder = root / 'revisions' / version.revision
                if self.shared:
                    revision_stamp(folder)
                files = snapshot(folder)
                card = history.card_fields(m['revisions'][version.revision])
            self._check_credits(m, files)
            if (files, card) == (base_files, base_card):
                raise NothingChanged()

            def check():
                self._recheck(key, m)
                if snapshot(root / 'revisions' / current) != base_files:
                    raise StaleBase('The saved files changed. Reload and open Time machine again.')
                if not repo and snapshot(root / 'revisions' / version.revision) != files:
                    raise StaleBase('That earlier save changed. Open Time machine again.')

            game = self._publish_version(root, m, files, card, {'restored_from': version.revision},
                                         f'Brought back version {number}', repo, commits, refs, check,
                                         legacy_files={current: base_files, version.revision: files}, tree=tree)
            return game, files
