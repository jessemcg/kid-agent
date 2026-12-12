"""Optional parent package detection and one private, byte-verified snapshot per visual."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from ..paths import RESOURCES
from .pi import PiError, agent_env, executable, trusted_agent

VERSION = '0.5.0'
PACKAGE = f'npm:pi-openui@{VERSION}'
COMMAND = f'pi install {PACKAGE}'
PACKAGE_DIR = Path('npm/node_modules/pi-openui')
ENTRY = 'src/pi/extension.ts'
ADAPTERS = ('visual-policy.ts',)


def manifest():
    spec = json.loads((RESOURCES / f'openui-{VERSION}.json').read_text())
    files = spec['files']
    if (spec['version'] != VERSION or spec['entry'] != ENTRY or ENTRY not in files or 'package.json' not in files
            or not all((name == 'package.json' or re.fullmatch(r'src/[a-zA-Z0-9_/.-]+\.ts', name)
                       and '..' not in Path(name).parts) and re.fullmatch(r'[a-f0-9]{64}', digest)
                       for name, digest in files.items())):
        raise ValueError('Invalid packaged pi-openui manifest.')
    return files


def check_bundle():
    manifest()
    for name in (*ADAPTERS, 'visual-viewer.mjs'):
        if not (RESOURCES / name).is_file():
            raise ValueError('Missing visual adapter.')


@dataclass(frozen=True)
class Availability:
    state: str
    program: str | None = None
    node: str | None = None

    @property
    def ready(self):
        return self.state == 'ready'


def package_files(source):
    """Yield only approved bytes; never stage dependencies, symlinks or unlisted files."""
    root = (source / PACKAGE_DIR).resolve(strict=True)
    for name, digest in manifest().items():
        path = root / name
        if path.resolve(strict=True) != path:
            raise ValueError('Unexpected pi-openui file.')
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as file:
            if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
                raise ValueError('Unexpected pi-openui file type.')
            data = file.read(512 * 1024 + 1)
        if sha256(data).hexdigest() != digest:
            raise ValueError('Unrecognized pi-openui package.')
        yield name, data


def probe(source=None):
    try:
        program = executable()
    except PiError:
        return Availability('no-pi')
    source = source or trusted_agent()
    if not os.path.lexists(source / PACKAGE_DIR):
        return Availability('absent', program)
    try:
        for _ in package_files(source):
            pass
    except (OSError, ValueError, RuntimeError):
        return Availability('incompatible', program)
    path = agent_env(source, program).get('PATH', os.defpath)
    env = {'PATH': path, 'LANG': 'C.UTF-8', 'PI_OFFLINE': '1'}

    def version(binary):
        try:
            result = subprocess.run([binary, '--version'], env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=2, check=True)
        except (OSError, subprocess.SubprocessError):
            return ()
        match = re.fullmatch(rb'v?(\d+)\.(\d+)\.(\d+)\s*', result.stdout)
        return tuple(map(int, match.groups())) if match else ()

    node = shutil.which('node', path=path)
    if not node or version(node) < (22, 18):
        return Availability('no-node', program)
    if version(program) < (1, 9, 1):
        return Availability('old-pi', program)
    from ..learn.visual import viewer_ready
    node = os.path.abspath(node)
    try:
        if viewer_ready(node):
            return Availability('ready', program, node)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return Availability('viewer-failed', program)


def stage(root, source):
    for name, data in package_files(source):
        path = root / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(data)
    for name in ADAPTERS:
        shutil.copyfile(RESOURCES / name, root / name)


def offer_install(terminal, output):
    state = probe()
    if state.ready:
        print('Visual answers: using the compatible pi-openui already installed for Pi.', file=output)
    elif state.state == 'viewer-failed':
        print('The local visual viewer could not draw its test frame. Kid Agent is installed.', file=output)
    elif state.state == 'incompatible':
        print(f'Visual answers need the reviewed pi-openui {VERSION}. Your existing Pi package was left alone.', file=output)
    elif state.state == 'absent':
        print('This optional extension will also be available in your normal Pi profile.', file=output)
        print('Install pi-openui for visual answers? [y/N] ', end='', flush=True, file=output)
        if terminal.readline().strip().lower() not in ('y', 'yes'):
            return
        env = os.environ.copy()  # normal Pi profile, unlike Kid Agent model runs
        env['PATH'] = agent_env(trusted_agent(), state.program).get('PATH', os.defpath)
        try:
            if subprocess.run([state.program, 'install', PACKAGE], env=env, cwd=Path.home()).returncode == 0:
                return
        except OSError:
            pass
        print(f'Optional pi-openui installation failed. Kid Agent is installed; try {COMMAND} later.', file=output)


def terminal_offer(path='/dev/tty'):
    # The bootstrap may be piped into bash. A tty is not seekable, so use
    # separate text streams rather than Python's buffered update mode (r+).
    with open(path, 'r') as terminal, open(path, 'w', buffering=1) as output:
        offer_install(terminal, output)


if __name__ == '__main__':
    terminal_offer()
