#!/usr/bin/python3
"""Installed non-editable dispatcher. Hold a shared lock for the app lifetime."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys


def main():
    base = os.environ.get('XDG_STATE_HOME', '')
    root = (Path(base) if os.path.isabs(base) else Path.home() / '.local/state') / 'kid-agent-install'
    if root.is_symlink():
        raise ValueError('Invalid Kid Agent installation.')
    update = Path(sys.argv[0]).name == 'kid-agent-update'
    with os.fdopen(os.open(root / 'maintenance.lock', os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC), 'rb') as lease:
        fcntl.flock(lease, fcntl.LOCK_SH | fcntl.LOCK_NB)
        m = json.loads((root / 'receipt.json').read_bytes())
        if m['schema'] != 1 or m['origin'] != 'https://github.com/jessemcg/kid-agent.git' or m['branch'] != 'refs/heads/main':
            raise ValueError('Unrecognized installation receipt.')
        if not re.fullmatch('[a-f0-9]{40}', m['current']):
            raise ValueError('Invalid release selection.')
        lock = m['releases'][m['current']]['lock']
        if not re.fullmatch('[a-f0-9]{64}', lock):
            raise ValueError('Invalid runtime selection.')
        source = root / 'releases' / m['current']
        runtime = root / 'runtimes' / lock
        if source.is_symlink() or runtime.is_symlink() or (runtime / 'ready').read_text() != lock or hashlib.sha256((source / 'uv.lock').read_bytes()).hexdigest() != lock:
            raise ValueError('Missing or invalid runtime/release. No fallback was used.')
        env = {k:v for k,v in os.environ.items() if k not in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','UV_PROJECT_ENVIRONMENT')}
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        if update:
            # The updater loads from the initial bootstrap copy, not a potentially modified release.
            return run_update(root, m, env, lease)
        child = subprocess.Popen([runtime / 'bin/python', '-m', 'kid_agent', *sys.argv[1:]], cwd=source, env=env,
                                 pass_fds=(lease.fileno(),))
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda received, _: child.send_signal(received) if child.poll() is None else None)
        return child.wait()


def run_update(root, m, env, lease):
    # Place only the fixed installed receipt-bound maintenance code on Python's import path.
    base = root / 'driver'
    if base.is_symlink():
        raise ValueError('The installed maintenance driver is invalid.')
    expected = m['driver']
    for name in ('__init__.py', 'paths.py', 'maintenance/__init__.py', 'maintenance/cli.py'):
        p = base / 'kid_agent' / name
        if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest() != expected[name]:
            raise ValueError('The installed maintenance driver was changed.')
    lease.close()
    os.chdir(base)
    os.execve('/usr/bin/python3', ['/usr/bin/python3', '-m', 'kid_agent.maintenance.cli', *sys.argv[1:]], env)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'Kid Agent: {exc}', file=sys.stderr)
        raise SystemExit(1) from None
