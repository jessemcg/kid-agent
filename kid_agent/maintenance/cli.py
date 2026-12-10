"""Standalone installation and release switching; no application data access."""
import argparse
from contextlib import ExitStack, contextmanager
import fcntl
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
from time import monotonic

from ..paths import APP_ID, atomic, encode, existing_private_dir, manifest, private_dir, rename_path_new, same_entry, sync_dir, xdg

ORIGIN = 'https://github.com/jessemcg/kid-agent.git'
BRANCH = 'refs/heads/main'
UV_VERSION = '0.11.8'  # Same standalone baseline as Focus.
HASH = re.compile(r'[a-f0-9]{40}\Z')
DIGEST = re.compile(r'[a-f0-9]{64}\Z')
SAFE = re.compile(r'[a-zA-Z0-9_.-]+\Z')
DRIVER = ('__init__.py', 'paths.py', 'maintenance/__init__.py', 'maintenance/cli.py')
ARCHIVE_LIMIT = 96 * 1024 * 1024
ARCHIVE_CHUNK = 1024 * 1024


def environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'UV_')) and k not in ('VIRTUAL_ENV','PYTHONHOME','PYTHONPATH')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0', PYTHONDONTWRITEBYTECODE='1')
    return env


def cmd(*args, cwd=None, env=None, capture=False, timeout=90):
    return subprocess.run(args, cwd=cwd, env=env or environment(), check=True,
                          stdout=subprocess.PIPE if capture else None, timeout=timeout).stdout


def spool_archive(cache, rev, packed, *, timeout=90):
    """Cap Git's total tar bytes and deadline before extracting any member."""
    args = ['git', '--git-dir', str(cache), 'archive', '--format=tar', rev]
    deadline = monotonic() + timeout
    size = 0
    with subprocess.Popen(args, env=environment(), stdout=subprocess.PIPE) as process:
        try:
            pipe = process.stdout.fileno()
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
                    raise subprocess.TimeoutExpired(args, timeout)
                block = os.read(pipe, min(ARCHIVE_CHUNK, ARCHIVE_LIMIT + 1 - size))
                if not block:
                    break
                size += len(block)
                if size > ARCHIVE_LIMIT:
                    raise ValueError('Release archive too large.')
                packed.write(block)
            code = process.wait(timeout=max(0, deadline - monotonic()))
            if code:
                raise subprocess.CalledProcessError(code, args)
        finally:
            if process.poll() is None:
                process.kill()
    packed.seek(0)


def extract_archive(packed, target):
    size = packed.seek(0, os.SEEK_END)
    packed.seek(0)
    with tarfile.open(fileobj=packed, mode='r:') as tar:
        names = set()
        for member in tar:
            parts = PurePosixPath(member.name).parts
            if (not parts or member.name != '/'.join(parts)
                    or any(not SAFE.fullmatch(p) or p in ('.', '..', '.git', '.venv', '__pycache__') for p in parts)
                    or member.name in names or member.type not in (tarfile.DIRTYPE, tarfile.REGTYPE, tarfile.AREGTYPE)
                    or member.issparse() or len(names) > 2000):
                raise ValueError('Unexpected release archive member.')
            names.add(member.name)
            p = target.joinpath(*parts)
            if member.isdir():
                p.mkdir(mode=0o700)
            else:
                if member.size < 0 or member.offset_data + member.size > size:
                    raise ValueError('Invalid release archive member size.')
                with tar.extractfile(member) as stream, p.open('xb') as dest:
                    shutil.copyfileobj(stream, dest, ARCHIVE_CHUNK)
                    os.fchmod(dest.fileno(), 0o755 if member.mode & 0o111 else 0o644)
                    dest.flush()
                    os.fsync(dest.fileno())


def file_digest(p):
    st = p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError(f'Not an owned regular file: {p}')
    with p.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def tree_digest(root, *, links=False):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Missing or non-directory release.')
    d = hashlib.sha256()
    for folder, directories, files in os.walk(root):
        base = Path(folder)
        # Stable and includes empty/injected directories and executable bits.
        directories.sort()
        for name in directories[:]:
            path = base / name
            if path.is_symlink():
                if not links or path != root / 'lib64' or os.readlink(path) != 'lib':
                    raise ValueError('Installation contains a linked directory.')
                directories.remove(name)
                d.update(b'L\0lib64\0lib\0')
            else:
                d.update(b'D\0' + str(path.relative_to(root)).encode() + b'\0')
        for name in sorted(files):
            p = base / name
            mode = p.lstat().st_mode
            value = 'link:' + os.readlink(p) if links and stat.S_ISLNK(mode) else file_digest(p)
            d.update(b'F\0' + str(p.relative_to(root)).encode() + b'\0' + str(mode & 0o777).encode()
                     + b'\0' + value.encode() + b'\0')
    return d.hexdigest()


class Staging(ExitStack):
    """Track only directories created by this attempt, across an exclusive rename."""

    def __init__(self):
        super().__init__()
        self.entries = []

    def remember(self, path, *destinations):
        # Hold the inode open until settlement so a replacement cannot recycle it.
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        self.callback(os.close, fd)
        self.entries.append((os.fstat(fd), (path, *destinations)))

    def discard(self, receipt):
        selected = set(receipt['releases']) | {r['lock'] for r in receipt['releases'].values()}
        removable = []
        for identity, paths in self.entries:
            owned = [p for p in paths if same_entry(p, identity)]
            if not owned and not any(os.path.lexists(p) for p in paths):
                continue
            if len(owned) != 1 or owned[0].name in selected:
                raise ValueError('Could not verify ownership of update staging. No staged files were removed.')
            removable.append((existing_private_dir(owned[0]), identity))
        for path, identity in removable:
            if not same_entry(path, identity):
                raise ValueError('Update staging changed during cleanup.')
            shutil.rmtree(path)
            sync_dir(path.parent)


class Install:
    def __init__(self, *, origin=ORIGIN):
        self.origin = origin  # local origins are injectable by tests, not the public CLI
        self.root = xdg('STATE', '.local/state') / 'kid-agent-install'
        self.receipt = self.root / 'receipt.json'
        self.releases = self.root / 'releases'
        self.runtimes = self.root / 'runtimes'
        self.private_uv = self.root / 'uv'
        self.cache = self.root / 'git'
        self.locker = self.root / 'maintenance.lock'

    @contextmanager
    def lock(self):
        private_dir(self.root)
        fd = os.open(self.locker, os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR | os.O_CLOEXEC, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Close Kid Agent and any other maintenance command before continuing.') from None
            yield
        finally:
            os.close(fd)

    def git(self, *args, capture=False):
        return cmd('git', '--git-dir', str(self.cache), *args, capture=capture)

    def fetch(self):
        if not self.cache.exists():
            self.git('init', '--bare', '--quiet')
            self.cache.chmod(0o700)
        private_dir(self.cache)
        # Explicit repository and branch. No project remotes, hooks, or checkouts.
        self.git('-c', 'core.hooksPath=/dev/null', 'fetch', '--quiet', '--no-tags', self.origin, f'+{BRANCH}:refs/kid-agent/candidate')
        rev = self.git('rev-parse', 'refs/kid-agent/candidate^{commit}', capture=True).decode().strip()
        if not HASH.fullmatch(rev):
            raise ValueError('Upstream did not return a valid commit.')
        return rev

    def load(self):
        m = manifest(self.receipt, limit=1024 * 1024)
        if m['origin'] != self.origin or m['branch'] != BRANCH or not isinstance(m['releases'], dict) or not isinstance(m['owned'], dict):
            raise ValueError('Install receipt does not match the official branch.')
        if m['current'] not in m['releases'] or m['previous'] is not None and m['previous'] not in m['releases']:
            raise ValueError('Install receipt points to an unknown release.')
        if set(m['owned']) != {str(x) for x in self.external_paths()}:
            raise ValueError('Install locations do not match their ownership receipt. Run with the original XDG paths.')
        return m

    def validate_release(self, m, rev):
        recorded = m['releases'][rev]
        if not HASH.fullmatch(rev) or not DIGEST.fullmatch(recorded['lock']) or not DIGEST.fullmatch(recorded['tree']):
            raise ValueError('Invalid release receipt.')
        source = self.releases / rev
        if tree_digest(source) != recorded['tree'] or file_digest(source / 'uv.lock') != recorded['lock']:
            raise ValueError(f'Release {rev[:8]} is modified; maintenance refused.')
        runtime = self.runtimes / recorded['lock']
        if (runtime.is_symlink() or not (runtime / 'bin/python').is_file() or not (runtime / 'ready').is_file()
                or (runtime / 'ready').read_text() != recorded['lock'] or tree_digest(runtime, links=True) != recorded['runtime']):
            raise ValueError('The release runtime is missing, modified or unowned.')
        return source, runtime

    def validate_external(self, m):
        base = self.root / 'driver'
        if tree_digest(base) != m['driver_tree']:
            raise ValueError('The installed maintenance driver was changed.')
        pending = m.get('pending_icons', {})
        if not isinstance(pending, dict) or pending.keys() - {str(p) for p in self.external_paths()[3:]}:
            raise ValueError('Invalid pending icon receipt.')
        for name, artifact in m['owned'].items():
            p = Path(name)
            if file_digest(p) not in (artifact['digest'], pending.get(name)) or stat.S_IMODE(p.stat().st_mode) != artifact['mode']:
                raise ValueError(f'The install file {p} was changed; maintenance refused.')

    def locate_uv(self, m):
        if 'private_uv' in m:
            if file_digest(self.private_uv) != m['private_uv']:
                raise ValueError('The installed private uv was changed.')
            return str(self.private_uv)
        for candidate in (shutil.which('uv'), str(Path.home() / '.local/bin/uv')):
            if not candidate or not os.access(candidate, os.X_OK) or not os.path.isfile(candidate):
                continue
            try:
                version = cmd(candidate, '--version', capture=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                continue
            match = re.match(rb'uv (\d+)\.(\d+)\.(\d+)\b', version)
            if match and tuple(map(int, match.groups())) >= tuple(map(int, UV_VERSION.split('.'))):
                return candidate
        if m['current'] is not None:
            raise ValueError(f'This update needs uv {UV_VERSION} or newer. Install uv and retry.')
        with open('/dev/tty', 'w') as output, open('/dev/tty') as terminal:
            print(f'Download a private copy of uv {UV_VERSION} from Astral for Kid Agent (no sudo)? [Y/n] ',
                  end='', file=output, flush=True)
            if terminal.readline().lower() not in ('\n', 'y\n', 'yes\n'):
                raise ValueError('Private uv installation cancelled.')
        with tempfile.TemporaryDirectory(dir=self.root) as folder:
            script = Path(folder) / 'install.sh'
            tools = Path(folder) / 'tools'
            cmd('curl', '-fsSL', '--proto', '=https', '--proto-redir', '=https', '--tlsv1.2',
                f'https://astral.sh/uv/{UV_VERSION}/install.sh', '-o', str(script))
            cmd('sh', str(script), env=dict(environment(), UV_UNMANAGED_INSTALL=str(tools)), timeout=180)
            binary = tools / 'uv'
            digest = file_digest(binary)
            if cmd(str(binary), '--version', capture=True).split()[:2] != [b'uv', UV_VERSION.encode()]:
                raise ValueError('Unexpected private uv version.')
            os.link(binary, self.private_uv)  # Exclusive publication on the same filesystem.
            m['private_uv'] = digest
        return str(self.private_uv)

    def check(self, source, runtime):
        cmd(str(runtime / 'bin/python'), '-m', 'kid_agent', '--check', cwd=source, timeout=45)

    def stage(self, rev, m, staging):
        private_dir(self.releases)
        private_dir(self.runtimes)
        if rev in m['releases']:
            self.check(*self.validate_release(m, rev))
            return m['releases'][rev]
        target = self.releases / rev
        if target.exists() or target.is_symlink():
            raise ValueError('An unowned release directory exists; did not overwrite it.')
        tmp = Path(tempfile.mkdtemp(prefix='.stage-', dir=self.releases))
        staging.remember(tmp, target)
        with tempfile.TemporaryFile(dir=self.root) as packed:
            spool_archive(self.cache, rev, packed)
            extract_archive(packed, tmp)
        lock = file_digest(tmp / 'uv.lock')
        runtime = self.runtimes / lock
        if not any(r['lock'] == lock for r in m['releases'].values()):
            if os.path.lexists(runtime):
                raise ValueError('An unowned runtime exists; did not overwrite it.')
            uv = self.locate_uv(m)
            runtime.mkdir(mode=0o700)  # Reserve it before giving the location to uv.
            staging.remember(runtime)
            env = environment()
            env.update(UV_PROJECT_ENVIRONMENT=str(runtime), UV_LINK_MODE='copy')
            cmd(uv, 'sync', '--locked', '--python', '3.13', '--managed-python', '--no-install-project',
                cwd=tmp, env=env, timeout=600)
            atomic(runtime / 'ready', lock.encode())
        else:
            existing = next(key for key, row in m['releases'].items() if row['lock'] == lock)
            self.validate_release(m, existing)
        self.check(tmp, runtime)
        digest = tree_digest(tmp)
        for folder, _, _ in os.walk(tmp, topdown=False):
            sync_dir(folder)
        rename_path_new(tmp, target)
        sync_dir(self.releases)
        return {'tree': digest, 'lock': lock, 'runtime': tree_digest(runtime, links=True)}

    def external_paths(self):
        b = Path.home() / '.local/bin'
        p = xdg('DATA', '.local/share')
        icon_dir = p / 'icons/hicolor'
        return [b / 'kid-agent', b / 'kid-agent-update', p / 'applications' / (APP_ID + '.desktop'),
                icon_dir / 'scalable/apps' / (APP_ID + '.svg'), icon_dir / 'scalable/apps' / (APP_ID + '-symbolic.svg'),
                icon_dir / '512x512/apps' / (APP_ID + '.png')]

    def refresh_icon_cache(self):
        theme = xdg('DATA', '.local/share') / 'icons/hicolor'
        try:
            # Notify running desktops and rebuild stale indexes from other installers.
            os.utime(theme, None)
            tool = shutil.which('gtk-update-icon-cache') or shutil.which('gtk4-update-icon-cache')
            if tool:
                cmd(tool, '--force', '--ignore-theme-index', str(theme))
        except (OSError, subprocess.SubprocessError) as exc:
            print(f'Could not refresh the desktop icon cache: {exc}', file=sys.stderr)

    def external(self, source):
        paths = self.external_paths()
        launcher = (source / 'scripts/dispatch.py').read_bytes()
        desktop = (source / 'scripts/kid-agent.desktop').read_text()
        # Desktop Exec quoting and string escaping are separate from shell quoting.
        escape = str(paths[0]).replace('\\', '\\\\\\\\').replace('"', '\\\\\\"').replace('$', '\\\\$').replace('`', '\\\\`').replace('%', '%%')
        desktop = desktop.replace('Exec=kid-agent', 'Exec="' + escape + '"').encode()
        icons = [(source / 'kid_agent/resources/icons' / p.name).read_bytes() for p in paths[3:]]
        return [(p, raw, 0o755 if i < 2 else 0o644) for i, (p, raw) in enumerate(zip(paths, [launcher, launcher, desktop, *icons]))]

    def _proposed(self, m, rev, record):
        proposed = dict(m, current=rev, previous=m['current'], releases={**m['releases'], rev: record})
        # Commit the selection before touching external files. Until finalized,
        # only the exact old and new bytes are valid for each changing icon.
        icons = self.releases / rev / 'kid_agent/resources/icons'
        pending = {}
        for path in self.external_paths()[3:]:
            digest = file_digest(icons / path.name)
            if digest != m['owned'][str(path)]['digest']:
                pending[str(path)] = digest
        if pending:
            proposed['pending_icons'] = pending
        return proposed

    def _finish_icons(self, m):
        if not m.get('pending_icons'):
            return m
        self.validate_external(m)
        owned = m['owned'].copy()
        for name, target in m['pending_icons'].items():
            path = Path(name)
            raw = (self.releases / m['current'] / 'kid_agent/resources/icons' / path.name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != target:
                raise ValueError('Release icon does not match the pending receipt.')
            if file_digest(path) != target:
                atomic(path, raw, owned[name]['mode'])
            else:
                sync_dir(path.parent)  # Retry after a post-replace sync failure.
            owned[name] = dict(owned[name], digest=target)
        self.refresh_icon_cache()
        final = dict(m, owned=owned)
        del final['pending_icons']
        self._write_receipt(final)
        return final

    def _write_receipt(self, proposed):
        atomic(self.receipt, encode(proposed))

    def _resolve_failed_switch(self, old, proposed, staging=None):
        try:
            actual = self.load()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError('Could not verify the install receipt. No staged files were removed.') from exc
        if proposed is not None and actual == proposed:
            # atomic() can fail after replacing the receipt but before syncing its parent.
            try:
                sync_dir(self.root)
            except (OSError, KeyboardInterrupt) as exc:
                raise ValueError('The new receipt is selected, but syncing it failed. The selected release was kept.') from exc
            return True
        if actual != old:
            raise ValueError('The install receipt changed unexpectedly. No staged files were removed.')
        if staging is not None:
            staging.discard(old)
        return False

    def initial(self):
        with self.lock():
            if self.receipt.exists() or self.receipt.is_symlink():
                raise ValueError('Already installed. Use kid-agent-update.')
            for p in self.external_paths():
                if p.exists() or p.is_symlink():
                    raise ValueError(f'{p} already exists and is not owned by this install.')
            driver = self.root / 'driver'
            internal = (self.cache, self.releases, self.runtimes, driver)
            if any(p.exists() or p.is_symlink() for p in (*internal, self.private_uv)):
                raise ValueError('There is unowned or interrupted installation content. Did not adopt it.')
            m = dict(schema=1, origin=self.origin, branch=BRANCH, current=None, previous=None, releases={}, owned={})
            owned = []
            try:
                rev = self.fetch()
                with Staging() as staging:
                    record = self.stage(rev, m, staging)
                driver.mkdir(mode=0o700)
                m['driver'] = {}
                for name in DRIVER:
                    destination = driver / 'kid_agent' / name
                    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    raw = (self.releases / rev / 'kid_agent' / name).read_bytes()
                    atomic(destination, raw)
                    m['driver'][name] = hashlib.sha256(raw).hexdigest()
                m['driver_tree'] = tree_digest(driver)
                for p, raw, mode in self.external(self.releases / rev):
                    p.parent.mkdir(parents=True, exist_ok=True)
                    # Exclusive creation (including when another installer races).
                    fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, mode)
                    owned.append(p)
                    with os.fdopen(fd, 'wb') as f:
                        os.fchmod(f.fileno(), mode)
                        f.write(raw)
                        f.flush()
                        os.fsync(f.fileno())
                    sync_dir(p.parent)
                    m['owned'][str(p)] = {'digest': hashlib.sha256(raw).hexdigest(), 'mode': mode}
                self._write_receipt(self._proposed(m, rev, record))
                self.refresh_icon_cache()
            except BaseException:
                if not self.receipt.exists():
                    if 'private_uv' in m:
                        self.private_uv.unlink(missing_ok=True)
                    for p in owned:
                        p.unlink(missing_ok=True)
                    for directory in internal:
                        shutil.rmtree(directory, ignore_errors=True)
                raise
        return f'Installed {rev[:10]}. Run ~/.local/bin/kid-agent to play offline.'

    def update(self, action):
        with self.lock():
            m = self.load()
            self.validate_external(m)
            self.validate_release(m, m['current'])
            if action in ('update', 'rollback'):
                m = self._finish_icons(m)
            if action == 'uninstall':
                for rev in m['releases']:
                    self.validate_release(m, rev)
                if set(p.name for p in self.releases.iterdir()) != set(m['releases']) or set(p.name for p in self.runtimes.iterdir()) != {r['lock'] for r in m['releases'].values()}:
                    raise ValueError('Unowned or interrupted staging content exists. Did not remove installation files.')
                if 'private_uv' in m:
                    self.locate_uv(m)  # Verify ownership before removing anything.
                with open('/dev/tty', 'w') as output, open('/dev/tty') as terminal:
                    print('Remove Kid Agent, its installed releases, runtimes and launchers? '
                          'Settings, games, artwork and Pi will stay.\nPress Enter to uninstall, or Ctrl+C to cancel: ',
                          end='', file=output, flush=True)
                    if terminal.readline() != '\n':
                        raise ValueError('Uninstall cancelled; no files removed.')
                if 'private_uv' in m:
                    self.private_uv.unlink()
                for name in m['owned']:
                    Path(name).unlink()
                for root in (self.releases, self.runtimes, self.cache, self.root / 'driver'):
                    shutil.rmtree(root)
                self.receipt.unlink()
                self.refresh_icon_cache()
                return 'Removed Kid Agent’s installation. Settings, games and artwork were preserved.'
            if action == 'rollback':
                rev = m['previous']
                if not rev:
                    raise ValueError('There is no previous release to roll back to.')
                self.check(*self.validate_release(m, rev))
                proposed = self._proposed(m, rev, m['releases'][rev])
                try:
                    self._write_receipt(proposed)
                except BaseException:
                    if not self._resolve_failed_switch(m, proposed):
                        raise
                self._finish_icons(proposed)
                return f'Rolled back to {rev[:10]}.'
            rev = self.fetch()
            # Compare against every previously activated revision, including after rollback.
            for old in m['releases']:
                try:
                    self.git('merge-base', '--is-ancestor', old, rev)
                except subprocess.CalledProcessError as exc:
                    raise ValueError('Official main is not a fast-forward of the installed history. Nothing changed.') from exc
            if rev == m['current']:
                return 'Already up to date.'
            if action == 'check':
                return f'Update available: {rev[:10]}.'
            with Staging() as staging:
                proposed = None
                try:
                    record = self.stage(rev, m, staging)
                    proposed = self._proposed(m, rev, record)
                    self._write_receipt(proposed)
                except BaseException:
                    if not self._resolve_failed_switch(m, proposed, staging):
                        raise
            self._finish_icons(proposed)
            return f'Updated to {rev[:10]}. Previous release retained.'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='kid-agent-update', description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--rollback', action='store_true')
    group.add_argument('--uninstall', action='store_true')
    group.add_argument('--check', action='store_true')
    group.add_argument('--install', action='store_true', help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if os.geteuid() == 0:
            raise ValueError('Run Kid Agent maintenance as a normal user, not root.')
        installer = Install()
        action = 'uninstall' if args.uninstall else 'rollback' if args.rollback else 'check' if args.check else 'update'
        print(installer.initial() if args.install else installer.update(action))
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        print(f'Kid Agent maintenance: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    def interrupted(*_):
        raise KeyboardInterrupt('Maintenance interrupted; the selected release was not reset.')

    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    raise SystemExit(main())
