"""Trusted Pi invocation. Never use settings or resources from a game cwd."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from ..paths import atomic, encode, private_dir, run_dir
from ..settings import MODEL

FLAGS = ['--offline', '--no-session', '--no-extensions', '--no-mcp', '--no-builtin-tools',
         '--no-skills', '--no-prompt-templates', '--no-context-files', '--no-themes', '--no-approve']


def executable():
    program = shutil.which('pi')
    if not program:
        raise ValueError('Pi is not installed. Offline Play is still available.')
    return program


def verify_version(program, env, cwd):
    result = subprocess.run([program, '--offline', '--no-extensions', '--no-mcp', '--version'], cwd=cwd, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10)
    version = re.fullmatch(rb'1\.(\d+)\.(\d+)\s*', result.stdout)
    if result.returncode or not version or int(version[1]) < 7:
        raise ValueError('Kid Agent needs Pi 1.7 or a compatible later Pi 1.x release.')


def trusted_agent():
    return Path(os.environ.get('PI_CODING_AGENT_DIR') or Path.home() / '.pi/agent').absolute()


def agent_env(directory):
    # Strip harness control flags, add only parameters owned by Kid Agent.
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('PI_', 'KID_AGENT_', 'TAVILY_', 'NODE_', 'npm_config_'))
           and k not in ('BASH_ENV', 'ENV', 'PYTHONPATH', 'PYTHONHOME')}
    env['PI_CODING_AGENT_DIR'] = str(directory)
    env['PI_OFFLINE'] = '1'  # catalog maintenance off; explicit model use still allowed
    return env


def prepare(root, model=None, source=None):
    directory = private_dir(root / 'pi')
    neutral = private_dir(root / 'neutral')
    source = source or trusted_agent()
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
                                                'compaction': {'enabled': False}, 'quietStartup': True,
                                                'defaultThinkingLevel': 'off'}))
    return directory, neutral


def models():
    with run_dir('models') as home:
        directory, neutral = prepare(Path(home))
        env = agent_env(directory)
        program = executable()
        verify_version(program, env, neutral)
        p = subprocess.run([program, '--agent-dir', str(directory), *FLAGS, '--list-models'],
                           cwd=neutral, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
        if p.returncode or len(p.stdout) > 2 * 1024 * 1024:
            raise ValueError('Pi could not list available models.')
        choices = set()
        for line in p.stdout.decode().splitlines():
            fields = line.split()
            if len(fields) >= 3 and fields[0] != 'provider':
                selection = '/'.join(fields[:2])
                if MODEL.fullmatch(selection):
                    choices.add(selection)
        return sorted(choices, key=str.casefold)
