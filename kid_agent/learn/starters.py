"""One private, tool-free Pi turn, owned and reaped by a background worker."""
import os
import pty
from queue import Empty, Queue
import signal
import subprocess
from time import monotonic
from uuid import uuid4

from ..agent.bridge import Bridge
from .suggestions import starter_questions

STARTER_TIMEOUT = 10


def generate(model, age, themes, recent, cancel, authorized, *, source=None, timeout=STARTER_TIMEOUT):
    deadline = monotonic() + timeout

    def allowed():
        return not cancel.is_set() and monotonic() < deadline and authorized()

    def budget():
        if cancel.is_set() or not authorized():
            raise InterruptedError('The starter request was cancelled.')
        left = deadline - monotonic()
        if left <= 0:
            raise TimeoutError('Starter request timed out.')
        return left

    events = Queue()
    bridge = process = master = None
    request = uuid4().hex
    try:
        budget()
        bridge = Bridge('learn-starters', model, age, None, lambda *event: events.put_nowait(event),
                        source=source, thinking='off', startup_budget=budget)
        budget()
        # Pi's interactive extension needs a terminal. Nothing is read by the
        # app except authenticated bridge events. Drain and discard PTY bytes.
        master, slave = pty.openpty()
        try:
            os.set_blocking(master, False)
            process = subprocess.Popen(bridge.argv, cwd=bridge.cwd, env={**bridge.env, 'TERM': 'xterm-256color'},
                                       stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        finally:
            os.close(slave)
        while True:
            left = budget()
            try:
                os.read(master, 65536)
            except BlockingIOError:
                pass
            except OSError:
                return ()  # closed PTY
            if process.poll() is not None:
                return ()
            try:
                kind, turn, reply_id, payload = events.get(timeout=min(.05, left))
            except Empty:
                continue
            if kind == 'ready':
                budget()  # verify again after Pi startup and before dispatch
                bridge.submit(1, request, 'Themes: ' + '; '.join(themes), authorize=allowed)
            elif kind == 'unavailable':
                return ()
            elif (turn, reply_id) == (1, request) and kind != 'busy':
                budget()
                return starter_questions(payload, recent) if kind == 'completed' else ()
    finally:
        if bridge:
            bridge.close()
        try:
            if process:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                process.wait()
        finally:
            if master is not None:
                os.close(master)
