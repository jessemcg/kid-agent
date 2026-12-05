"""Manual standalone update handoff. No polling or network access on app startup."""
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic, sleep

from .cli import HASH, Install, file_digest

SOURCE = Path(__file__).resolve().parents[2]


def commands(install, receipt):
    paths = install.external_paths()[:2]
    for p in paths:
        if file_digest(p) != receipt['owned'][str(p)]['digest'] or not os.access(p, os.X_OK):
            raise ValueError('The installed launcher or updater has changed.')
    return paths


def standalone(install=None, source=SOURCE):
    install = install or Install()
    if source.parent != install.releases or not HASH.fullmatch(source.name):
        return False
    try:
        receipt = install.load()
        return receipt['current'] == source.name and bool(commands(install, receipt))
    except (OSError, ValueError, TypeError, KeyError):
        return False


def start():
    if not standalone():
        raise ValueError('Kid Agent couldn’t verify this installation. No files were changed.')
    subprocess.Popen([sys.executable, '-B', '-m', __name__], cwd=SOURCE, close_fds=True,
                     start_new_session=True, stdin=subprocess.DEVNULL)


def update(install, source, timeout=20):
    # Both dispatcher and app hold the shared lease. Do not inherit it, guess a
    # startup delay, or bypass the updater's own exclusive-lock and receipt checks.
    end = monotonic() + timeout
    with install.locker.open('rb') as lease:
        while True:
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if monotonic() >= end:
                    raise ValueError('Kid Agent is still running. Close it and try again.')
                sleep(.1)
        receipt = install.load()
        if install.releases / receipt['current'] != source:
            raise ValueError('The selected release has changed. Reopen Kid Agent.')
        _, updater = commands(install, receipt)
    with tempfile.TemporaryFile() as log:
        result = subprocess.run([updater], cwd=Path.home(), stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT)
        log.seek(max(0, log.tell() - 2048))
        lines = log.read().decode(errors='replace').strip().splitlines()
    if result.returncode:
        raise ValueError(lines[-1][:500] if lines else 'The updater did not complete.')
    return lines[-1][:500] if lines else 'Update complete.'


def main():
    import gi
    gi.require_version('Gtk', '4.0')
    from gi.repository import Gio, GLib, Gtk
    from threading import Thread

    install = Install()
    app = Gtk.Application(application_id='com.mcglaw.KidAgent.Update', flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(_):
        win = Gtk.ApplicationWindow(application=app, title='Kid Agent Update', default_width=420)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ('top', 'bottom', 'start', 'end'):
            box.set_property('margin-' + side, 20)
        label = Gtk.Label(label='Checking GitHub and updating Kid Agent…', wrap=True)
        box.append(label)
        reopen = Gtk.Button(label='Reopen Kid Agent')
        box.append(reopen)
        reopen.set_visible(False)
        win.set_child(box)
        win.connect('close-request', lambda *_: not reopen.get_visible())

        def launch(*_):
            try:
                launcher, _ = commands(install, install.load())
                subprocess.Popen([launcher], cwd=Path.home(), start_new_session=True)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                label.set_label(f'Could not reopen Kid Agent: {exc}')
                reopen.set_visible(True)
            else:
                app.quit()
            return False

        def finished(message, success):
            label.set_label(message)
            if success:
                GLib.timeout_add(1500, launch)
            else:
                reopen.set_visible(True)
            return False

        def work():
            try:
                message = update(install, SOURCE)
            except Exception as exc:
                GLib.idle_add(finished, f'Could not update Kid Agent.\n\n{exc}', False)
            else:
                GLib.idle_add(finished, message + '\nReopening Kid Agent…', True)

        reopen.connect('clicked', launch)
        win.present()
        Thread(target=work, daemon=True).start()

    app.connect('activate', activate)
    return app.run([])


if __name__ == '__main__':
    raise SystemExit(main())
