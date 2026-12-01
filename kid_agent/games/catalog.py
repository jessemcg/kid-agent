"""Project owners, immutable publication, and explicit revision selection."""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

from ..paths import RESOURCES, atomic, data, encode, manifest, private_dir, sync_dir
from .files import fingerprint, materialize, snapshot

ID = re.compile(r'[0-9a-f]{32}\Z')
BLANK = {'index.html': b'''<!doctype html><html><head><meta charset="utf-8"><title>My game</title>
<link rel="stylesheet" href="style.css"></head><body>
<main><h1>Your game starts here</h1><p>What should happen when you press Space?</p></main>
<script type="module" src="game.js"></script></body></html>''',
         'style.css': b'body { background: #182335; color: white; font: 1.25em system-ui; text-align: center; margin: 12vh 1em; }\n',
         'game.js': b'// Add your game rules here.\n'}


def plain(text, limit, label):
    if not isinstance(text, str) or not text.strip() or len(text) > limit or any(ord(c) < 32 for c in text):
        raise ValueError(f'Invalid {label}.')
    return text.strip()


@dataclass(frozen=True)
class Game:
    id: str
    title: str
    controls: str
    goal: str
    files: Path
    cover: str = 'assets/cover.png'
    starter: bool = False
    revision: str = ''


@dataclass(frozen=True)
class Plan:
    title: str
    goal: str
    controls: str
    check: str
    changes: str

    def __post_init__(self):
        for field, limit in [('title', 70), ('goal', 240), ('controls', 240), ('check', 300), ('changes', 1200)]:
            plain(getattr(self, field), limit, field)

    def text(self):
        return f'{self.title}\nGoal: {self.goal}\nControls: {self.controls}\nHow to tell it works: {self.check}\nChanges: {self.changes}'


@dataclass(frozen=True)
class Approval:
    project: str
    revision: str
    base_digest: str
    model: str
    plan: Plan
    digest: str

    @classmethod
    def bind(cls, game, files, model, plan):
        base = fingerprint(files)
        fields = [game.id, game.revision, base, model, plan.text()]
        return cls(game.id, game.revision, base, model, plan, sha256(encode(fields)).hexdigest())


class GameCatalog:
    def __init__(self, root=None):
        self.root = root or data() / 'projects'

    def starters(self):
        for name in ('snake', 'pong'):
            p = RESOURCES / 'starters' / name
            m = manifest(p / 'pack.json')
            if m['id'] != name:
                raise ValueError('Starter identity mismatch.')
            yield Game(name, m['title'], m['controls'], m['goal'], p / 'files', m['thumbnail'], True)

    def directory(self, key):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise ValueError('Invalid project ID.')
        return private_dir(self.root / key)

    def _read(self, key):
        path = self.directory(key)
        m = manifest(path / 'project.json')
        revisions = m.get('revisions')
        if m.get('id') != key or not isinstance(revisions, dict) or m.get('current') not in revisions:
            raise ValueError('Invalid project manifest.')
        if any(not ID.fullmatch(rev) for rev in revisions):
            raise ValueError('Invalid revision ID.')
        return path, m

    def read(self, key):
        p, m = self._read(key)
        rev = m['current']
        details = m['revisions'][rev]
        return Game(key, plain(details['title'], 70, 'title'), plain(details['controls'], 240, 'controls'),
                    plain(details['goal'], 240, 'goal'), p / 'revisions' / rev, revision=rev), m

    def projects(self, kept_only=False):
        errors = []
        games = []
        if not self.root.exists():
            return games, errors
        private_dir(self.root)
        for p in sorted(self.root.iterdir()):
            if not ID.fullmatch(p.name):
                continue
            try:
                g, m = self.read(p.name)
                if not kept_only or m['revisions'][m['current']]['kept']:
                    games.append(g)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                errors.append(f'Could not open project {p.name[:8]}: {exc}')
        return sorted(games, key=lambda g: (g.title.casefold(), g.id)), errors

    def create(self, starter=None):
        if starter and (not starter.starter or starter not in tuple(self.starters())):
            raise ValueError('Not a known starter.')
        key, rev = uuid4().hex, uuid4().hex
        private_dir(self.root)
        tmp = Path(tempfile.mkdtemp(dir=self.root, prefix='.new-'))
        try:
            revisions = private_dir(tmp / 'revisions')
            materialize(revisions / rev, snapshot(starter.files) if starter else BLANK)
            title = starter.title + ' Remix' if starter else 'My new game'
            m = {'schema': 1, 'id': key, 'current': rev, 'provenance': {'starter': starter.id} if starter else {'blank': True},
                 'revisions': {rev: {'title': title, 'controls': starter.controls if starter else 'Not decided yet.',
                                     'goal': starter.goal if starter else 'Make up a goal.', 'kept': False}}}
            if starter:
                pack = manifest(starter.files.parent / 'pack.json')
                m['provenance'].update({k: pack[k] for k in ('upstream', 'revision', 'sha256', 'license')})
            atomic(tmp / 'project.json', encode(m))
            os.rename(tmp, self.root / key)
            sync_dir(self.root)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return self.read(key)[0]

    @contextmanager
    def _lock(self, key):
        path = self.directory(key)
        fd = os.open(path / '.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield self._read(key)
        finally:
            os.close(fd)

    def base(self, approved):
        g, _ = self.read(approved.project)
        files = snapshot(g.files)
        if Approval.bind(g, files, approved.model, approved.plan) != approved:
            raise ValueError('The project changed. Review and approve the plan again.')
        return files

    def keep(self, approved, files):
        with self._lock(approved.project) as (root, m):
            self.base(approved)
            rev = uuid4().hex
            revisions = private_dir(root / 'revisions')
            new = revisions / rev
            try:
                materialize(new, files)
                sync_dir(revisions)
                self.base(approved)
                m['revisions'][rev] = {'title': approved.plan.title, 'controls': approved.plan.controls,
                                      'goal': approved.plan.goal, 'kept': True, 'parent': m['current'],
                                      'approved_plan': approved.digest, 'playtest': 'manual'}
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
