"""Parent owns the process, snapshot and independent stop action."""
import os
from pathlib import Path
import signal
import subprocess
import sys
from threading import Lock, Thread

from ..paths import run_dir
from ..games.files import materialize


def player_environment():
    names = ('PATH', 'LANG', 'LANGUAGE', 'LC_ALL', 'LC_CTYPE', 'DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY',
             'XDG_RUNTIME_DIR', 'XDG_SESSION_TYPE', 'XDG_DATA_DIRS', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_CURRENT_DESKTOP',
             'GDK_BACKEND', 'GDK_SCALE', 'GDK_DPI_SCALE', 'GTK_THEME', 'GSETTINGS_SCHEMA_DIR')
    env = {name: os.environ[name] for name in names if name in os.environ}
    # WebKit's DMA-BUF presentation path can retain a sync_file per frame
    # until the WebProcess hits RLIMIT_NOFILE. Avoid that path in players only.
    env['WEBKIT_DISABLE_DMABUF_RENDERER'] = '1'
    return env


class BuildPlaytest:
    """One disposable player per build. Stop/reset may race background startup."""
    def __init__(self, title):
        self.title = title
        self.lock = Lock()
        self.closed = False
        self.player = None

    def _stop(self):
        if self.player and self.player.process.poll() is None:
            self.player.stop()
        self.player = None

    def open_prototype(self, html):
        if not isinstance(html, str) or not html.strip() or len(html) > 48000:
            raise ValueError('Use one nonempty HTML document of up to 48,000 characters.')
        return self.open({'index.html': html.encode('utf-8')})

    def open(self, files):
        with self.lock:
            if self.closed:
                raise ValueError('This build has ended.')
            self._stop()
        player = Player(files, self.title, lambda _: None)
        with self.lock:
            self.player = player
            if self.closed:
                self._stop()
                raise ValueError('This build has ended.')
        return {'title': f'Kid Agent · {self.title}', 'pid': player.process.pid}

    def alive(self, pid):
        with self.lock:
            return (not self.closed and self.player is not None and self.player.process.pid == pid
                    and self.player.process.poll() is None)

    def returncode(self):
        with self.lock:
            return self.player.process.poll() if self.player else None

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()


class Player:
    def __init__(self, files, title, finished):
        self.tmp = run_dir('play')
        root = Path(self.tmp.name)
        try:
            materialize(root / 'game', files)
            env = player_environment()
            env.update(HOME=str(root), XDG_CONFIG_HOME=str(root / 'config'), XDG_DATA_HOME=str(root / 'data'),
                       XDG_CACHE_HOME=str(root / 'cache'), XDG_STATE_HOME=str(root / 'state'), PYTHONDONTWRITEBYTECODE='1')
            app_root = Path(__file__).resolve().parents[2]
            # The app owns this import root; no dependency on the launcher's cwd/PYTHONPATH.
            env['PYTHONPATH'] = str(app_root)
            self.process = subprocess.Popen([sys.executable, '-m', 'kid_agent.player', str(root / 'game'), title],
                                            env=env, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                            close_fds=True, start_new_session=True)
        except Exception:
            self.tmp.cleanup()
            raise
        self.stopped = False
        Thread(target=self._wait, args=(finished,), daemon=True).start()

    def _wait(self, finished):
        code = self.process.wait()
        self.process.stdin.close()
        self._kill_group()
        self.tmp.cleanup()
        finished(code if not self.stopped else -99)

    def _kill_group(self):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def stop(self):
        self.stopped = True
        self._kill_group()
