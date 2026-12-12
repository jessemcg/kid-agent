"""Maintainer-only: build the offline JS from the exact reviewed pi-openui sources.

From the repo root: python -m scripts.build_visual_viewer /path/to/pi/profile /path/to/esbuild
No download, package install or build step is needed on a child's computer.
"""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from kid_agent.agent.openui import package_files
from kid_agent.paths import RESOURCES


def build(profile, esbuild):
    if subprocess.check_output([esbuild, '--version'], text=True).strip() != '0.28.2':
        raise ValueError('Use esbuild 0.28.2 to reproduce the checked-in viewer.')
    with TemporaryDirectory() as folder:
        root = Path(folder)
        for name, data in package_files(profile):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for name in ('visual-viewer.ts', 'visual-policy.ts'):
            (root / name).write_bytes((RESOURCES / name).read_bytes())
        js = subprocess.check_output([esbuild, 'visual-viewer.ts', '--bundle', '--format=esm',
                                      '--platform=node', '--target=node22', '--charset=utf8'], cwd=root)
        (RESOURCES / 'visual-viewer.mjs').write_bytes(js)


if __name__ == '__main__':
    build(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
