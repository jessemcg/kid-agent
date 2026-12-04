"""Trusted Pi invocation. Never use settings or resources from a game cwd."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
from time import monotonic

from ..paths import atomic, encode, private_dir, run_dir
from ..settings import MODEL

FLAGS = ['--offline', '--no-session', '--no-extensions', '--no-mcp', '--no-builtin-tools',
         '--no-skills', '--no-prompt-templates', '--no-context-files', '--no-themes', '--no-approve']


class PiError(ValueError):
    """Safe to display without exposing provider configuration or subprocess output."""


def managed_bin():
    return Path.home() / '.local/share/pi-node/current/bin'


def executable():
    program = shutil.which('pi')
    if not program and shutil.which('node', path=str(managed_bin())):
        # A GNOME launcher does not source shell startup files.
        program = shutil.which('pi', path=str(managed_bin()))
    if not program:
        raise PiError('Could not find Pi. Install Pi or make it available on PATH.')
    return os.path.abspath(program)


def verify_version(program, env, cwd, *, budget=None):
    argv = [program, '--offline', '--no-extensions', '--no-mcp', '--version']
    if budget is None:
        result = subprocess.run(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
        output, code = result.stdout, result.returncode
    else:
        # The starter budget includes even the version subprocess. Poll so a
        # cancelled job does not have to wait for Pi to finish starting.
        deadline = monotonic() + min(10, budget())
        with subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              start_new_session=True) as process:
            try:
                while True:
                    left = min(deadline - monotonic(), budget())
                    if left <= 0:
                        raise TimeoutError('Pi version check timed out.')
                    try:
                        output, _ = process.communicate(timeout=min(.05, left))
                        code = process.returncode
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait()
    version = re.fullmatch(rb'1\.(\d+)\.(\d+)\s*', output)
    if code or not version or int(version[1]) < 7:
        raise PiError('Kid Agent needs Pi 1.7 or a compatible later Pi 1.x release.')


def trusted_agent():
    return Path(os.environ.get('PI_CODING_AGENT_DIR') or Path.home() / '.pi/agent').absolute()


def agent_env(directory, program):
    # Strip harness control flags, add only parameters owned by Kid Agent.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PI_', 'KID_AGENT_', 'NODE_', 'npm_config_'))
           and k not in ('BASH_ENV', 'ENV', 'PYTHONPATH', 'PYTHONHOME')}
    if Path(program).parent == managed_bin():
        # The managed Pi script uses /usr/bin/env node; use its matching Node.
        env['PATH'] = os.pathsep.join((str(managed_bin()), env.get('PATH') or os.defpath))
    env['PI_CODING_AGENT_DIR'] = str(directory)
    env['PI_OFFLINE'] = '1'  # catalog maintenance off; explicit model use still allowed
    return env


def prepare(root, model=None, source=None):
    directory = private_dir(root / 'pi')
    neutral = private_dir(root / 'neutral')
    source = source or trusted_agent()
    # Pi's interactive UI probes these helpers even with built-in tools disabled.
    # Reuse only the two known binaries, not the parent's bin directory or PATH.
    for name in ('fd', 'rg'):
        helper = source / 'bin' / name
        if helper.is_file() and os.access(helper, os.X_OK):
            (private_dir(directory / 'bin') / name).symlink_to(helper.resolve())
    auth = source / 'auth.json'
    if auth.is_file():
        # Reference Pi's trusted credentials. Never copy them or give their path to a model.
        (directory / 'auth.json').symlink_to(auth.resolve())
    catalogue = source / 'models.json'
    if catalogue.is_file():
        with catalogue.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('The Pi model catalog is too large.')
        cfg = json.loads(raw)
        providers = cfg.get('providers', {})
        if model:
            provider = model.split('/')[0]
            providers = {provider: providers[provider]} if provider in providers else {}

        def command_free(value):
            if isinstance(value, str):
                return not value.lstrip().startswith('!')
            if isinstance(value, dict):
                return all(command_free(x) for x in value.values())
            if isinstance(value, list):
                return all(command_free(x) for x in value)
            return True

        if model and not all(command_free(x) for x in providers.values()):
            raise ValueError('This Pi provider uses a shell credential command. Choose a different model.')
        providers = {k: v for k, v in providers.items() if command_free(v)}
        atomic(directory / 'models.json', encode({'providers': providers}))
    atomic(directory / 'settings.json', encode({'retry': {'enabled': False, 'provider': {'maxRetries': 0}},
                                                'compaction': {'enabled': False}, 'quietStartup': False,
                                                'defaultThinkingLevel': 'off', 'hideThinkingBlock': False,
                                                'tuiMode': 'regular', 'theme': 'light/dark'}))
    return directory, neutral


def parse_models(output):
    """Read Pi's model table as model IDs mapped to advertised reasoning support."""
    choices = {}
    thinking = None
    for line in output.splitlines():
        fields = line.split()
        if fields[:2] == ['provider', 'model'] and 'thinking' in fields:
            thinking = fields.index('thinking')
        elif thinking is not None and len(fields) > thinking and fields[thinking] in ('yes', 'no'):
            selection = '/'.join(fields[:2])
            if len(selection) <= 240 and MODEL.fullmatch(selection):
                choices[selection] = fields[thinking] == 'yes'
        elif line.startswith('No models available.'):
            return {}
    if thinking is None:
        raise PiError('Pi returned an unrecognized model list.')
    return dict(sorted(choices.items(), key=lambda item: item[0].casefold()))


def models():
    program = executable()
    with run_dir('models') as home:
        directory, neutral = prepare(Path(home))
        env = agent_env(directory, program)
        verify_version(program, env, neutral)
        p = subprocess.run([program, '--agent-dir', str(directory), *FLAGS, '--list-models'],
                           cwd=neutral, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
        if p.returncode or len(p.stdout) > 2 * 1024 * 1024:
            raise PiError('Pi could not list available models.')
        return parse_models(p.stdout.decode())
