"""Kid Agent's bundled pi-openui and private, verified Tutor snapshot."""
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
PACKAGE_DIR = RESOURCES / 'vendor' / f'pi-openui-{VERSION}'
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


def package_files():
    """Yield only approved bytes; never stage dependencies, symlinks or unlisted files."""
    root = PACKAGE_DIR.resolve(strict=True)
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


def check_bundle():
    for _ in package_files():
        pass
    for name in (*ADAPTERS, 'visual-viewer.mjs'):
        if not (RESOURCES / name).is_file():
            raise ValueError('Missing visual adapter.')


@dataclass(frozen=True)
class Availability:
    state: str
    node: str | None = None

    @property
    def ready(self):
        return self.state == 'ready'


def probe(source=None):
    try:
        program = executable()
    except PiError:
        return Availability('no-pi')
    try:
        check_bundle()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        return Availability('bundle-failed')
    path = agent_env(source or trusted_agent(), program).get('PATH', os.defpath)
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
        return Availability('no-node')
    if version(program) < (1, 9, 1):
        return Availability('old-pi')
    from ..learn.visual import viewer_ready
    node = os.path.abspath(node)
    try:
        if viewer_ready(node):
            return Availability('ready', node)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return Availability('viewer-failed')


def stage(root):
    for name, data in package_files():
        path = root / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(data)
    for name in ADAPTERS:
        shutil.copyfile(RESOURCES / name, root / name)
