"""Private bare Git storage. No index, checkout, repository discovery or user config."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from hashlib import sha1, sha256
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
from time import monotonic, time
from unicodedata import category

from ..paths import atomic, encode, existing_private_dir, games_folder, manifest, rename_path_new, same_entry, sync_dir
from .files import COUNT, FILE, TOTAL, path_parts, snapshot, validate
from .metadata import CARD_LIMITS, FIRST_COMMIT, commit_message, plain

OID = re.compile(r'[0-9a-f]{40}\Z')
REVISION = re.compile(r'[0-9a-f]{32}\Z')
TAG = re.compile(r'v([1-9][0-9]{0,5})\Z')
ZERO = '0' * 40
MAIN = 'refs/heads/main'
PENDING = 'refs/kid-agent/pending'
REPO = 'history.git'
JOURNAL = '.history-transaction.json'
CONFIG = b'[core]\n\trepositoryformatversion = 0\n\tbare = true\n'
HEAD = b'ref: refs/heads/main\n'
IDENTITY = b'Kid Agent <kid-agent@localhost>'
ENV = {'PATH': os.defpath, 'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1',
       'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_SYSTEM': '/dev/null',
       'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_TERMINAL_PROMPT': '0'}
_LOCK = ContextVar('project_lock', default=())


@contextmanager
def inherit_lock(fd):
    # If Python dies while Git is still running, the next app process must not
    # recover this transaction until Git exits too. Inherit only the project lock.
    token = _LOCK.set((fd,))
    try:
        yield
    finally:
        _LOCK.reset(token)


class HistoryError(ValueError):
    pass


def damaged():
    return HistoryError('Time machine history is missing or damaged. You can still play the saved game.')


def executable():
    # Both standalone installers supply system Git. Do not inherit a custom helper or Git environment.
    git = shutil.which('git', path=os.defpath)
    if not git:
        raise HistoryError('Git is not installed. Time machine and new saves need Git; saved games can still be played.')
    return git


def check_git():
    version = _run([executable(), '--version'], cwd=Path('/'), limit=256, deadline=monotonic() + 3)
    if not version.startswith(b'git version '):
        raise HistoryError('Could not verify local Git.')


def _run(argv, *, cwd, data=b'', limit=4096, deadline):
    """Bound both runtime and output, including malformed compressed objects."""
    left = min(8, deadline - monotonic())
    if left <= 0:
        raise HistoryError('Git took too long. Try again.')
    until = monotonic() + left
    with tempfile.TemporaryFile() as stdin:
        stdin.write(data)
        stdin.seek(0)
        with subprocess.Popen(argv, cwd=cwd, env=ENV, stdin=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, umask=0o077, pass_fds=_LOCK.get()) as proc, selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            out = bytearray()
            try:
                while True:
                    remaining = until - monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise HistoryError('Git took too long. Try again.')
                    chunk = os.read(proc.stdout.fileno(), min(65536, limit - len(out) + 1))
                    if not chunk:
                        break
                    out.extend(chunk)
                    if len(out) > limit:
                        raise damaged()
                if proc.wait(timeout=max(0, until - monotonic())):
                    raise HistoryError('Git could not complete this history operation. Check disk space and try again.')
            except BaseException as exc:
                if proc.poll() is None:
                    proc.kill()
                if isinstance(exc, subprocess.TimeoutExpired):
                    raise HistoryError('Git took too long. Try again.') from exc
                raise
            return bytes(out)


def _regular(st, *, shared=False):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or (not shared and st.st_uid != os.getuid()):
        raise damaged()


def _small(path, limit, *, shared=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as stream:
        _regular(os.fstat(stream.fileno()), shared=shared)
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise damaged()
    return raw


def card_fields(row):
    card = {}
    for key, limit in CARD_LIMITS.items():
        raw = row.get(key)
        try:
            value = plain(raw, limit, key)
        except ValueError as exc:
            raise damaged() from exc
        if raw.splitlines() != [raw] or any(category(c) in ('Cc', 'Cs') for c in raw):
            raise damaged()
        card[key] = value
    return card


@dataclass(frozen=True)
class Commit:
    oid: str
    parent: str
    tree: str
    revision: str
    message: str


@dataclass(frozen=True)
class Version:
    number: int
    revision: str
    message: str
    current: bool


@dataclass(frozen=True)
class Versions:
    entries: tuple[Version, ...]
    receipt: str
    base_digest: str
    card: tuple[tuple[str, str], ...]


def check_folders(path, check):
    """Check permissions in the known Git directory layout during folder selection."""
    check(path)
    for name in ('objects', 'refs', 'refs/heads', 'refs/tags', 'refs/kid-agent'):
        folder = path / name
        if os.path.lexists(folder):
            check(folder)
            if name == 'objects':
                for prefix in folder.iterdir():
                    if not re.fullmatch('[0-9a-f]{2}', prefix.name):
                        raise damaged()
                    check(prefix)


class Repository:
    def __init__(self, path, *, create=False, interrupted=None, shared=False):
        self.shared = shared
        self.check_dir = games_folder if shared else existing_private_dir
        self.git = executable()
        self.path = path.absolute()
        self.deadline = monotonic() + 90
        self.written = set()
        self.interrupted = interrupted or {}
        if create:
            self.path.mkdir(mode=0o700)
            for name in ('objects', 'refs', 'refs/heads', 'refs/tags', 'refs/kid-agent'):
                (self.path / name).mkdir(mode=0o700)
            atomic(self.path / 'HEAD', HEAD)
            atomic(self.path / 'config', CONFIG)
            sync_dir(self.path / 'refs')
            sync_dir(self.path.parent)
        self._validate_layout()

    def _small(self, path, limit):
        return _small(path, limit, shared=self.shared)

    def _validate_layout(self):
        """The app writes loose objects and refs only. Refuse alternate stores/configuration."""
        self.check_dir(self.path)
        if (set(p.name for p in self.path.iterdir()) != {'HEAD', 'config', 'objects', 'refs'}
                or self._small(self.path / 'HEAD', 80) != HEAD or self._small(self.path / 'config', 256) != CONFIG):
            raise damaged()
        objects = self.check_dir(self.path / 'objects')
        count = 0
        for prefix in objects.iterdir():
            if not re.fullmatch('[0-9a-f]{2}', prefix.name):
                raise damaged()
            self.check_dir(prefix)
            for item in prefix.iterdir():
                count += 1
                if (count > 280_000 or monotonic() > self.deadline
                        or not re.fullmatch(r'(?:[0-9a-f]{38}|tmp_obj_[A-Za-z0-9]{6})', item.name)):
                    raise damaged()  # Git ignores a loose-object scratch file left by an interrupted write.
                st = item.lstat()
                _regular(st, shared=self.shared)
                if st.st_size > TOTAL:
                    raise damaged()
        self.refs()

    def run(self, *args, data=b'', limit=4096):
        return _run([self.git, '--no-pager', f'--git-dir={self.path}', '-c', 'core.hooksPath=/dev/null',
                     '-c', 'core.fsync=all', '-c', 'gc.auto=0', '-c', 'maintenance.auto=false', *args],
                    cwd=self.path, data=data, limit=limit, deadline=self.deadline)

    def refs(self):
        refs = {}
        folders = {'heads': re.compile('main'), 'tags': TAG, 'kid-agent': re.compile('pending')}
        root = self.check_dir(self.path / 'refs')
        if {p.name for p in root.iterdir()} != folders.keys():
            raise damaged()
        for folder, pattern in folders.items():
            for entry in self.check_dir(root / folder).iterdir():
                relative = f'refs/{folder}/{entry.name}'
                if relative in self.interrupted:
                    if self._small(entry, 41) not in self.interrupted[relative]:
                        raise damaged()
                    continue
                if len(refs) > 2400 or not pattern.fullmatch(entry.name):
                    raise damaged()
                value = self._small(entry, 41)
                if not re.fullmatch(rb'[0-9a-f]{40}\n', value) or value == ZERO.encode() + b'\n':
                    raise damaged()
                refs[relative] = value[:-1].decode('ascii')
        return refs

    def clear_interrupted_locks(self):
        # Under the inherited app lock, only journal-owned Git scratch files
        # with expected bytes may be left over. Ref values are never force-moved.
        for name, expected in self.interrupted.items():
            path = self.path / name
            if os.path.lexists(path):
                if self._small(path, 41) not in expected:
                    raise damaged()
                path.unlink()
                sync_dir(path.parent)
        self.interrupted = {}

    def transaction(self, commands):
        if commands:
            self.run('update-ref', '--no-deref', '--stdin', data=(
                'start\n' + ''.join(f'option no-deref\n{line}\n' for line in commands) + 'prepare\ncommit\n').encode('ascii'))
        for folder in ('heads', 'tags', 'kid-agent'):
            for item in (self.path / 'refs' / folder).iterdir():
                fd = os.open(item, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
                try:
                    _regular(os.fstat(fd), shared=self.shared)
                    os.fsync(fd)
                finally:
                    os.close(fd)
            sync_dir(self.path / 'refs' / folder)
        sync_dir(self.path / 'refs')

    def _written_oid(self, result):
        oid = result.decode('ascii').strip()
        if not OID.fullmatch(oid):
            raise damaged()
        self.written.add(oid[:2])
        return oid

    def sync_objects(self):
        for prefix in self.written:
            sync_dir(self.path / 'objects' / prefix)
        sync_dir(self.path / 'objects')
        self.written.clear()

    def _blob(self, data):
        return self._written_oid(self.run('hash-object', '-w', '--no-filters', '--stdin', data=data, limit=41))

    def _tree(self, children):
        rows = []
        for name, child in children.items():
            is_tree = isinstance(child, dict)
            mode = '040000 tree' if is_tree else '100644 blob'
            oid = self._tree(child) if is_tree else child
            rows.append(f'{mode} {oid}\t{name}\0'.encode('ascii'))
        return self._written_oid(self.run('mktree', '-z', data=b''.join(rows), limit=41))

    def tree(self, files, card):
        validate(files)
        game = {}
        for name, raw in files.items():
            parts = path_parts(name)
            parent = game
            for part in parts[:-1]:
                parent = parent.setdefault(part, {})
            parent[parts[-1]] = self._blob(raw)
        return self._tree({'game': game, 'card.json': self._blob(encode(card_fields(card)))})

    def commit(self, tree, parent, revision, message, *, legacy=False):
        # Git requires dates. An imported save has no known time; use the Unix epoch as a sentinel.
        stamp = b'0' if legacy else str(int(time())).encode('ascii')
        identity = IDENTITY + b' ' + stamp + b' +0000\n'
        headers = f'tree {tree}\n'.encode('ascii') + (f'parent {parent}\n'.encode('ascii') if parent != ZERO else b'')
        raw = (headers + b'author ' + identity + b'committer ' + identity + b'\n'
               + commit_message(message).encode('utf-8') + b'\n\nKid-Agent-Revision: ' + revision.encode('ascii') + b'\n')
        # Raw commit data preserves every reviewed character; no commit-message cleanup or hooks.
        return self._written_oid(self.run('hash-object', '-t', 'commit', '-w', '--stdin', data=raw, limit=41))

    def _object(self, kind, oid, limit):
        raw = self.run('cat-file', kind, oid, limit=limit)
        header = f'{kind} {len(raw)}\0'.encode('ascii')
        if sha1(header + raw).hexdigest() != oid:
            raise damaged()  # Reject corruption and implicit type peeling by cat-file.
        return raw

    def read_commit(self, oid):
        raw = self._object('commit', oid, 1024)
        match = re.fullmatch(rb'tree ([a-f0-9]{40})\n(?:parent ([a-f0-9]{40})\n)?'
                             rb'author ' + re.escape(IDENTITY) + rb' ([0-9]{1,16}) \+0000\ncommitter '
                             + re.escape(IDENTITY) + rb' \3 \+0000\n\n([^\n]+)\n\nKid-Agent-Revision: ([a-f0-9]{32})\n', raw)
        if not match:
            raise damaged()
        tree, parent, _, note, rev = match.groups()
        try:
            return Commit(oid, parent.decode() if parent else ZERO, tree.decode(), rev.decode(), commit_message(note.decode()))
        except ValueError as exc:
            raise damaged() from exc

    def contents(self, commit):
        nodes = 0

        def children(oid):
            nonlocal nodes
            raw = self._object('tree', oid, COUNT * 110)
            pos = 0
            seen = set()
            while pos < len(raw):
                end = raw.find(b'\0', pos)
                if end == -1 or end + 21 > len(raw):
                    raise damaged()
                row = re.fullmatch(rb'(40000|100644) ([A-Za-z0-9_.-]{1,80})', raw[pos:end])
                if row is None or row[2] in seen:
                    raise damaged()
                nodes += 1
                if nodes > COUNT * 5 + 2:
                    raise damaged()
                seen.add(row[2])
                yield row[1] == b'40000', row[2].decode('ascii'), raw[end+1:end+21].hex()
                pos = end + 21
            if not seen:
                raise damaged()

        files = {}
        total = 0

        def walk(oid, prefix):
            nonlocal total
            for is_tree, name, child in children(oid):
                path = prefix + name
                parts = path_parts(path, directory=is_tree)
                if is_tree:
                    if len(parts) >= 5:
                        raise damaged()
                    walk(child, path + '/')
                else:
                    if len(files) >= COUNT:
                        raise damaged()
                    files[path] = raw = self._object('blob', child, min(FILE, TOTAL - total))
                    total += len(raw)

        card = None
        for is_tree, name, oid in children(commit.tree):
            if name == 'game' and is_tree:
                walk(oid, '')
            elif name == 'card.json' and not is_tree:
                raw = self._object('blob', oid, 4096)
                card = json.loads(raw)
                if not isinstance(card, dict) or card_fields(card) != card or encode(card) != raw:
                    raise damaged()
            else:
                raise damaged()
        if card is None:
            raise damaged()
        validate(files)
        return files, card


def kept_parents(rows):
    """Skip draft ancestors, but don't invent links between kept revisions."""
    parents = {}
    for rev, row in rows.items():
        if not row['kept']:
            continue
        seen = {rev}
        parent = row.get('parent')
        while parent is not None:
            if not isinstance(parent, str) or parent in seen or parent not in rows:
                raise damaged()
            if rows[parent]['kept']:
                break
            seen.add(parent)
            parent = rows[parent].get('parent')
        parents[rev] = parent
    return parents


def legacy_order(rows):
    parents = kept_parents(rows)
    done = set()
    while parents:
        ready = min((rev for rev, parent in parents.items() if parent is None or parent in done), default=None)
        if ready is None:
            raise damaged()
        yield ready, parents.pop(ready)
        done.add(ready)


def legacy_message(number, *, snake):
    return FIRST_COMMIT if snake and number == 1 else 'Earlier save'


def published(repo, m):
    """Read and cross-check the lightweight tags, manifest ancestry and current tip."""
    refs = repo.refs()
    rows = m['revisions']
    parents = kept_parents(rows)
    if len(refs) != 1 + len(parents) or not parents:
        raise damaged()
    commits, seen = {}, {}
    for number in range(1, len(parents) + 1):
        oid = refs.get(f'refs/tags/v{number}')
        if oid is None:
            raise damaged()
        commit = repo.read_commit(oid)
        rev = commit.revision
        if rev not in parents or rev in seen or commit.parent != seen.get(parents[rev], ZERO):
            raise damaged()
        if parents[rev] is not None and parents[rev] not in seen:
            raise damaged()
        seen[rev] = oid
        commits[number] = commit
    if refs.get(MAIN) != seen.get(m['current']) or m['current'] not in seen:
        raise damaged()
    return commits, refs


def stage_import(root, staging, m, *, snake, overrides):
    repo = Repository(staging, create=True)
    commits, refs, by_revision = {}, {}, {}
    for number, (rev, parent) in enumerate(legacy_order(m['revisions']), 1):
        files = overrides[rev] if rev in overrides else snapshot(root / 'revisions' / rev)
        tree = repo.tree(files, card_fields(m['revisions'][rev]))
        message = legacy_message(number, snake=snake)
        oid = repo.commit(tree, by_revision.get(parent, ZERO), rev, message, legacy=True)
        by_revision[rev] = refs[f'refs/tags/v{number}'] = oid
        commits[number] = Commit(oid, by_revision.get(parent, ZERO), tree, rev, message)
    if commits:
        if m['current'] not in by_revision:
            raise damaged()
        refs[MAIN] = by_revision[m['current']]
    repo.sync_objects()
    repo.transaction([f'create {ref} {oid}' for ref, oid in refs.items()])
    return repo, commits, refs


def staging_path(root, revision):
    return root / f'.history-{revision}'


def refs_digest(refs):
    return sha256(encode(refs)).hexdigest()


def journal(root, old_rev, new_rev, old_oid, new_oid, number, refs, staged):
    record = {'schema': 1, 'old': old_rev, 'new': new_rev, 'before': old_oid, 'after': new_oid,
              'version': number, 'refs': refs_digest(refs), 'staged': staged}
    raw = encode(record)
    atomic(root / JOURNAL, raw)
    return raw


def pin(repo, refs, old, candidate, number):
    if repo.refs() != refs:
        raise damaged()
    repo.transaction([f'verify {MAIN} {old}', f'verify refs/tags/v{number} {ZERO}', f'create {PENDING} {candidate}'])


def recover(root, m, *, written=None, owned=None):
    """Finish or abandon a journal only as directed by the durable Play manifest."""
    try:
        record = manifest(root / JOURNAL, 2048)
        if written is not None and (_small(root / JOURNAL, 2048) != written or encode(record) != written):
            raise damaged()
    except FileNotFoundError:
        return
    if (record.keys() != {'schema', 'old', 'new', 'before', 'after', 'version', 'refs', 'staged'}
            or not all(isinstance(record[key], str) and REVISION.fullmatch(record[key]) for key in ('old', 'new'))
            or not all(isinstance(record[key], str) and OID.fullmatch(record[key]) for key in ('before', 'after'))
            or not isinstance(record['refs'], str) or not re.fullmatch(r'[0-9a-f]{64}', record['refs'])
            or type(record['version']) is not int or not 1 <= record['version'] <= 2400
            or type(record['staged']) is not bool or record['old'] == record['new']
            or record['before'] == record['after'] or record['after'] == ZERO):
        raise damaged()
    old_rev, new_rev, before, after = (record[k] for k in ('old', 'new', 'before', 'after'))
    tag = f"refs/tags/v{record['version']}"
    if m['current'] not in (old_rev, new_rev) or old_rev not in m['revisions']:
        raise damaged()
    selected = m['current'] == new_rev
    if (selected and (m.get('git_history') is not True or m['revisions'][new_rev].get('parent') != old_rev)
            or not selected and (new_rev in m['revisions'] or (m.get('git_history') is True) == record['staged'])):
        raise damaged()
    final, stage = root / REPO, staging_path(root, new_rev)
    has_stage = os.path.lexists(stage)
    location = stage if has_stage else final
    if (has_stage and (not record['staged'] or (os.path.lexists(final) and (selected or owned is None)))
            or record['staged'] and owned is not None and not same_entry(location, owned.get(location))):
        raise damaged()
    candidate_bytes = after.encode('ascii') + b'\n'
    locks = {MAIN + '.lock': (b'', candidate_bytes) if selected else (b'',),
             tag + '.lock': (b'', candidate_bytes) if selected else (b'',),
             PENDING + '.lock': (b'', candidate_bytes)}
    repo = Repository(location, interrupted=locks, shared=written is not None)
    refs = repo.refs()
    tip, tagged, pending = refs.get(MAIN, ZERO), refs.get(tag, ZERO), refs.get(PENDING, ZERO)
    original = {ref: oid for ref, oid in refs.items() if ref not in (MAIN, tag, PENDING)}
    if before != ZERO:
        original[MAIN] = before
    if (refs_digest(original) != record['refs'] or pending not in (ZERO, after)
            or (selected and (tip not in (before, after) or tagged not in (ZERO, after)))
            or (not selected and (tip != before or tagged != ZERO))):
        raise damaged()
    commit = repo.read_commit(after)
    if (commit.revision != new_rev or commit.parent != before
            or before != ZERO and repo.read_commit(before).revision != old_rev):
        raise damaged()
    repo.clear_interrupted_locks()
    if selected:
        # A replace may have succeeded before fsync raised. Persist the manifest before touching refs.
        sync_dir(root)
        if has_stage:  # Also finish journals from releases that moved history after the manifest.
            rename_path_new(stage, final)
            sync_dir(root)
            repo.path = final.absolute()
        commands = [f'update {MAIN} {after} {tip}' if tip != after else f'verify {MAIN} {after}',
                    f'create {tag} {after}' if tagged == ZERO else f'verify {tag} {after}',
                    f'delete {PENDING} {after}' if pending == after else f'verify {PENDING} {ZERO}']
        repo.transaction(commands)
    else:
        if pending == after:
            repo.transaction([f'verify {MAIN} {before}', f'verify {tag} {ZERO}', f'delete {PENDING} {after}'])
        # Only remove a completed unpublished copy whose contents still match our candidate.
        copy = root / 'revisions' / new_rev
        if os.path.lexists(copy) and (owned is None or same_entry(copy, owned.get(copy))):
            files, _ = repo.contents(commit)
            try:
                unchanged = snapshot(copy) == files
            except (OSError, ValueError):
                unchanged = False
            if unchanged:
                shutil.rmtree(copy)
                sync_dir(copy.parent)
    (root / JOURNAL).unlink()
    sync_dir(root)
    if not selected and record['staged'] and (owned is None or same_entry(location, owned.get(location))):
        shutil.rmtree(location)
        sync_dir(root)
