"""Project owners, immutable publication, and explicit revision selection."""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile
from uuid import uuid4

from ..paths import RESOURCES, atomic, data, encode, existing_private_dir, manifest, private_dir, sync_dir
from .files import DIR, fingerprint, materialize, snapshot
from .metadata import CARD_LIMITS, card_changes, plain

ID = re.compile(r'[0-9a-f]{32}\Z')
SNAKE_ID = '4149b89d9bf75defa39b9b8de405998f'
SNAKE_MARKER = '.snake-initialized.json'
COVER = 'assets/cover.png'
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


@dataclass(frozen=True)
class Plan:
    title: str
    goal: str
    controls: str
    check: str
    changes: str

    def __post_init__(self):
        for field, limit in (CARD_LIMITS | {'check': 300, 'changes': 1200}).items():
            plain(getattr(self, field), limit, field)

    def text(self):
        return f'{self.title}\nGoal: {self.goal}\nControls: {self.controls}\nHow to tell it works: {self.check}\nChanges: {self.changes}'


@dataclass(frozen=True)
class DirectChange:
    instruction: str

    def __post_init__(self):
        instruction = self.instruction.strip() if isinstance(self.instruction, str) else None
        object.__setattr__(self, 'instruction', plain(instruction, 6000, 'change'))

    def text(self):
        return self.instruction


@dataclass(frozen=True)
class Approval:
    project: str
    revision: str
    base_digest: str
    model: str
    request: Plan | DirectChange
    digest: str
    card: tuple[tuple[str, str], ...] = ()

    @classmethod
    def bind(cls, game, files, model, request):
        base = fingerprint(files)
        fields = [game.id, game.revision, base, model, request.text()]
        card = ()
        if isinstance(request, DirectChange):
            if not game.kept:
                raise ValueError('Save the game before making a direct change.')
            card = tuple((field, getattr(game, field)) for field in CARD_LIMITS)
            fields.extend(('direct-change', card))
        return cls(game.id, game.revision, base, model, request, sha256(encode(fields)).hexdigest(), card)


class StaleBase(ValueError):
    pass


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
def _file_lock(folder, name, *, wait=False):
    parent = os.open(folder, DIR)
    try:
        fd = os.open(name, os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK | os.O_RDWR,
                     0o600, dir_fd=parent)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise ValueError('Invalid library lock file.')
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
            except BlockingIOError as exc:
                raise BlockingIOError('This game is busy. Try again when it is ready.') from exc
            if not os.path.samestat(os.fstat(parent), folder.lstat()):
                raise ValueError('The game folder changed.')
            yield
        finally:
            os.close(fd)
    finally:
        os.close(parent)


class GameCatalog:
    def __init__(self, root=None):
        self.root = root or data() / 'projects'

    def _make_root(self):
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
        existing_private_dir(self.root)
        return existing_private_dir(self.root / key)

    def _read(self, key):
        path = self.directory(key)
        m = manifest(path / 'project.json')
        revisions, current = m.get('revisions'), m.get('current')
        if (m.get('id') != key or not isinstance(revisions, dict) or not isinstance(current, str)
                or current not in revisions):
            raise ValueError('Invalid project manifest.')
        for rev, row in revisions.items():
            if not ID.fullmatch(rev) or not isinstance(row, dict) or type(row.get('kept')) is not bool:
                raise ValueError('Invalid project revision.')
        return path, m

    @staticmethod
    def _game(path, m):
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
        return Game(m['id'], title, plain(details.get('controls'), 240, 'controls'),
                    plain(details.get('goal'), 240, 'goal'), files, revision=rev, kept=details['kept'])

    def read(self, key):
        path, m = self._read(key)
        return self._game(path, m), m

    def projects(self, kept_only=False):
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
        row = {'title': plain(title, 70, 'title'), 'controls': 'Not decided yet.',
               'goal': 'Make up a goal.', 'kept': False}
        self._make_root()
        key = uuid4().hex
        while key == SNAKE_ID or os.path.lexists(self.root / key):
            key = uuid4().hex
        return self._publish(key, row, BLANK, {'blank': True})

    def _publish(self, key, row, files, provenance, notice=None):
        rev = uuid4().hex
        tmp = Path(tempfile.mkdtemp(dir=self.root, prefix='.new-'))
        try:
            revisions = private_dir(tmp / 'revisions')
            materialize(revisions / rev, files)
            sync_dir(revisions)
            if notice is not None:
                # Keep credit with the project, outside the files visible to the worker/player.
                atomic(tmp / 'UPSTREAM.txt', notice)
            m = {'schema': 1, 'id': key, 'current': rev, 'provenance': provenance, 'revisions': {rev: row}}
            atomic(tmp / 'project.json', encode(m))
            os.rename(tmp, self.root / key)
            sync_dir(self.root)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return self.read(key)[0]

    @contextmanager
    def _lock(self, key):
        path, _ = self._read(key)
        with _file_lock(path, '.lock'):
            yield self._read(key)

    @contextmanager
    def access(self, key, expected=None):
        """Validate an existing current revision for native Files, open or play."""
        with self._lock(key) as (path, m):
            if expected is not None and m['current'] != expected:
                raise ValueError('The saved game changed. Open it again to use the current version.')
            game = self._game(path, m)
            existing_private_dir(game.files.parent)
            existing_private_dir(game.files)
            yield game

    def delete(self, key, expected, trash):
        # Serialize deletion of the reserved project with first-load recovery:
        # if publication succeeded but marking didn't, finish marking before Trash.
        if key == SNAKE_ID:
            self.directory(key)
            with _file_lock(self.root, '.library-lock', wait=True):
                self._delete(key, expected, trash)
        else:
            self._delete(key, expected, trash)

    def _delete(self, key, expected, trash):
        with self._lock(key) as (path, m):
            if m['current'] != expected:
                raise ValueError('The saved game changed. Refresh before deleting it.')
            self._game(path, m)
            if key == SNAKE_ID and not os.path.lexists(self.root / SNAKE_MARKER):
                self._complete_seed()
            trash(path)  # No permanent-delete fallback.

    def base(self, approved):
        with self._lock(approved.project) as (root, m):
            return self._check_base(approved, root, m)

    def _check_base(self, approved, root, m):
        message = 'The saved files or Play card changed. Reload the game before building again.'
        try:
            game = self._game(root, m)
            files = snapshot(game.files)
            current = Approval.bind(game, files, approved.model, approved.request)
        except (ValueError, OSError) as exc:
            raise StaleBase(message) from exc
        if current != approved:
            raise StaleBase(message)
        return files

    def keep(self, approved, files, *, proposed=None):
        with self._lock(approved.project) as (root, m):
            self._check_base(approved, root, m)
            if approved.card:
                changes = card_changes({} if proposed is None else proposed, dict(approved.card))
                receipt = {'approved_change': approved.digest}
            else:
                card_changes({} if proposed is None else proposed)  # Planned builds cannot override the plan.
                details = {field: getattr(approved.request, field) for field in CARD_LIMITS}
                receipt = {'approved_plan': approved.digest}
            rev = uuid4().hex
            revisions = existing_private_dir(root / 'revisions')
            new = revisions / rev
            try:
                materialize(new, files)
                sync_dir(revisions)
                _, m = self._read(approved.project)
                self._check_base(approved, root, m)
                if approved.card:
                    parent = m['revisions'][m['current']]
                    details = {field: parent[field] for field in CARD_LIMITS} | changes
                m['revisions'][rev] = {**details, **receipt, 'kept': True,
                                      'parent': m['current'], 'playtest': 'manual'}
                m['current'] = rev
                atomic(root / 'project.json', encode(m))
            except Exception:
                # Never remove a revision if replace succeeded and directory fsync failed.
                try:
                    still_old = self._read(approved.project)[1]['current'] != rev
                except Exception:
                    still_old = False
                if still_old:
                    shutil.rmtree(new, ignore_errors=True)
                raise
        return self.read(approved.project)[0]

    def restore(self, key, current, target):
        with self._lock(key) as (root, m):
            if m['current'] != current or not m['revisions'].get(target, {}).get('kept'):
                raise ValueError('That retained version is not available.')
            snapshot(root / 'revisions' / target)
            m['current'] = target
            atomic(root / 'project.json', encode(m))
        return self.read(key)[0]
