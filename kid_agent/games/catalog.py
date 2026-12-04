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
import unicodedata
from uuid import uuid4

from ..agent.limits import check_submit, utf16_units
from ..paths import MANIFEST_LIMIT, RESOURCES, atomic, data, encode, existing_private_dir, manifest, private_dir, sync_dir
from .cover import PATH as COVER
from . import history
from .files import DIR, fingerprint, materialize, snapshot, validate
from .ideas import SLOTS, choose as choose_ideas, from_manifest
from .metadata import BUILD_BRIEF_LIMIT, CARD_LIMITS, FIRST_COMMIT, PLAN_SUMMARY_LIMITS, card_changes, commit_message, plain

ID = re.compile(r'[0-9a-f]{32}\Z')
SNAKE_ID = '4149b89d9bf75defa39b9b8de405998f'
SNAKE_MARKER = '.snake-initialized.json'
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
            value = getattr(self, field)
            plain(value, limit, field)
            if value.splitlines() != [value] or any(unicodedata.category(c) in ('Cc', 'Cs') for c in value):
                raise ValueError(f'Invalid {field}. Use a single line.')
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
        instruction = self.instruction.strip() if isinstance(self.instruction, str) else None
        object.__setattr__(self, 'instruction', plain(instruction, 6000, 'change'))

    def worker_text(self):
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
        card = ()
        if isinstance(request, DirectChange):
            if not game.kept:
                raise ValueError('Save the game before making a direct change.')
            card = base_card
            fields.append('direct-change')
        return cls(game.id, game.revision, base, model, request, sha256(encode(fields)).hexdigest(), card, base_card)


class StaleBase(ValueError):
    pass


class NothingChanged(ValueError):
    def __init__(self):
        super().__init__('Nothing changed.')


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
            yield fd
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
        card = dict(title=title, controls=plain(details.get('controls'), 240, 'controls'),
                    goal=plain(details.get('goal'), 240, 'goal'))
        labels = choose_ideas(card, from_manifest(m.get('ideas'), rev)) if details['kept'] else {}
        return Game(m['id'], files=files, revision=rev, kept=details['kept'],
                    ideas=tuple(labels[slot] for slot in SLOTS if slot in labels), **card)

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
        with _file_lock(path, '.lock') as fd, history.inherit_lock(fd):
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

    def _history(self, root, m):
        history.recover(root, m)
        if 'git_history' in m:
            if m['git_history'] is not True:
                raise history.damaged()
            try:
                repo = history.Repository(root / history.REPO)
                commits, refs = history.published(repo, m)
            except FileNotFoundError as exc:
                raise history.damaged() from exc
            return repo, commits, refs
        if os.path.lexists(root / history.REPO):
            raise history.damaged()
        return None, {}, {}

    def _publish_version(self, root, m, files, card, details, message, repo, commits, refs, check, *,
                         legacy_files, labels=None, tree=None):
        old, rev = m['current'], uuid4().hex
        revisions = existing_private_dir(root / 'revisions')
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
        try:
            if staged:
                repo, commits, refs = history.stage_import(root, stage, m, snake=m['id'] == SNAKE_ID,
                                                           overrides=legacy_files)
            number = max(commits, default=0) + 1
            before = refs.get(history.MAIN, history.ZERO)
            after = repo.commit(tree or repo.tree(files, card), before, rev, message)
            repo.sync_objects()
            # Journal before the pin, so even interruption during pinning is recoverable.
            history.journal(root, old, rev, before, after, number, refs, staged)
            history.pin(repo, refs, before, after, number)
            with tempfile.TemporaryDirectory(dir=root, prefix='.new-revision-') as scratch:
                detached = Path(scratch) / rev
                materialize(detached, files)
                if os.path.lexists(revisions / rev):
                    raise ValueError('A new revision could not be allocated. Try again.')
                os.rename(detached, revisions / rev)
                sync_dir(revisions)
            if repo.refs() != {**refs, history.PENDING: after}:
                raise history.damaged()
            check()
            atomic(root / 'project.json', with_ideas if len(with_ideas) <= MANIFEST_LIMIT else core)
        except Exception:
            # Replacement can succeed even if its directory sync raises. Never ask for a second save
            # in that case, and never remove a selected (or unverifiable) revision.
            _, actual = self._read(m['id'])
            if actual['current'] != rev:
                try:
                    if os.path.lexists(root / history.JOURNAL):
                        history.recover(root, actual)
                    elif staged:
                        shutil.rmtree(stage, ignore_errors=True)
                except (OSError, ValueError):
                    pass  # Retain the journal for a later retry, not a guessed rollback.
                raise
        # Play is published. A temporary Git failure must not make the UI retry the publication.
        _, actual = self._read(m['id'])
        try:
            history.recover(root, actual)
        except (OSError, ValueError):
            pass  # Time machine or the next explicit publication will finish the idempotent transaction.
        return self._game(root, actual)

    def _recheck(self, key, original):
        _, actual = self._read(key)
        if actual != original:
            raise StaleBase('The saved game changed. Reload the game files before continuing.')
        return actual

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
        files = snapshot(root / 'revisions' / current)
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
        receipt = sha256(encode([m['id'], current, base_digest, card, binding])).hexdigest()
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
                files = snapshot(root / 'revisions' / version.revision)
                card = history.card_fields(m['revisions'][version.revision])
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
