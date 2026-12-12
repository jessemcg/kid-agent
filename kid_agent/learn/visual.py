"""Bounded offline rendering of a settled Tutor widget. No GTK in this module."""
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
from queue import Empty, Queue
import re
import select
import subprocess
import sys
from threading import Event
from time import monotonic
from unicodedata import category

from ..agent.limits import FRAME_LIMIT as LIMIT
from ..paths import RESOURCES, run_dir

FRAME_TIMEOUT = 5
STYLE = re.compile(r'[agmwrBIUS0-7J-Q]{0,6}')


def printable(text, limit):
    return (isinstance(text, str) and 0 < len(text) <= limit
            and all(category(c) not in ('Cc', 'Cs', 'Cf') for c in text))


@dataclass(frozen=True)
class Hit:
    id: str
    kind: str
    label: str
    active: bool
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class Frame:
    serial: int
    width: int
    rows: tuple
    hits: tuple


def decode_frame(raw, serial):
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.keys() != {'v', 'id', 'width', 'rows', 'hits'}
            or type(data['v']) is not int or data['v'] != 1 or type(data['id']) is not int or data['id'] != serial):
        raise ValueError('Invalid viewer frame.')
    rows, hits, width = data['rows'], data['hits'], data['width']
    if (type(width) is not int or not 20 <= width <= 120 or not isinstance(rows, list)
            or not 1 <= len(rows) <= 180 or not isinstance(hits, list) or len(hits) > 80):
        raise ValueError('Invalid viewer layout.')
    for row in rows:
        if not isinstance(row, list) or len(row) > width:
            raise ValueError('Invalid viewer row.')
        length = 0
        for run in row:
            if (not isinstance(run, list) or len(run) != 2 or not isinstance(run[0], str)
                    or not STYLE.fullmatch(run[0]) or not printable(run[1], 4 * width)):
                raise ValueError('Invalid text run.')
            length += len(run[1])
        if length > 4 * width:
            raise ValueError('Oversized text row.')
    targets = []
    seen = set()
    for row in hits:
        if not isinstance(row, dict) or row.keys() != Hit.__dataclass_fields__.keys():
            raise ValueError('Invalid hit target.')
        t = Hit(**row)
        if (not printable(t.id, 600) or t.id in seen or t.kind not in ('tab', 'faq', 'tip', 'pan')
                or not printable(t.label, 512) or type(t.active) is not bool
                or any(type(n) is not int for n in (t.x, t.y, t.w, t.h))
                or not 0 <= t.x < t.x + t.w <= width or not 0 <= t.y < t.y + t.h <= len(rows)):
            raise ValueError('Invalid hit target.')
        seen.add(t.id)
        targets.append(t)
    return Frame(serial, width, tuple(tuple(map(tuple, row)) for row in rows), tuple(targets))


class Viewer:
    """Single caller on a worker thread; one outstanding versioned pipe request."""
    def __init__(self, root, node, allowed):
        self.allowed = allowed
        self.serial = 0
        self.process = subprocess.Popen(
            [sys.executable, '-ISB', str(Path(__file__).resolve().with_name('visual_worker.py')),
             node, str(RESOURCES / 'visual-viewer.mjs')],
            env={'HOME': str(root), 'PATH': os.defpath, 'LANG': 'C.UTF-8', 'UV_THREADPOOL_SIZE': '2'},
            cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            start_new_session=True, bufsize=0)
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)

    def close(self):
        self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()

    def request(self, kind, *, until=None, **args):
        deadline = monotonic() + FRAME_TIMEOUT
        if until is not None:
            deadline = min(until, deadline)
        self.serial += 1
        data = json.dumps(dict(v=1, id=self.serial, kind=kind, **args), ensure_ascii=False, separators=(',', ':')).encode() + b'\n'
        if len(data) >= LIMIT:
            raise ValueError('Oversized viewer request.')
        pending = memoryview(data)
        buffer = bytearray()
        incoming, outgoing = self.process.stdout.fileno(), self.process.stdin.fileno()
        while self.allowed() and (left := deadline - monotonic()) > 0:
            readable, writable, _ = select.select([incoming], [outgoing] if pending else [], [], min(.05, left))
            if writable:
                try:
                    pending = pending[os.write(outgoing, pending[:32768]):]
                except BlockingIOError:
                    pass
            if readable:
                chunk = os.read(incoming, 32768)
                if not chunk:
                    raise ConnectionError('Visual renderer stopped.')
                buffer.extend(chunk)
                if len(buffer) >= LIMIT:
                    raise ValueError('Oversized viewer frame.')
                if b'\n' in buffer:
                    if pending or buffer.count(b'\n') != 1 or not buffer.endswith(b'\n'):
                        raise ValueError('Unexpected viewer data.')
                    return decode_frame(buffer[:-1], self.serial)
        raise TimeoutError('The visual renderer did not finish.')


def viewer_ready(node):
    """Exercise the actual sandbox, executable, bundle and frame protocol without Pi."""
    with run_dir('visual-check') as folder:
        viewer = Viewer(Path(folder), node, lambda: True)
        try:
            frame = viewer.request('load', width=40, lang=1, body='A local check.',
                                   source='root = Faq([FaqItem("Viewer check","A local check.")],false)')
            return any(hit.kind == 'faq' and hit.label == 'Viewer check' for hit in frame.hits)
        finally:
            viewer.close()


class VisualJob:
    """One offline viewer with in-memory state, independent of the Tutor once open."""
    def __init__(self, body, width, authorize, publish, node):
        self.body = body
        self.width, self.authorize, self.publish = width, authorize, publish
        self.node = node
        self.cancel = Event()
        self.commands = Queue(1)

    def allowed(self):
        return not self.cancel.is_set() and self.authorize()

    def run(self, artifact):
        try:
            if self.allowed():
                with run_dir('openui') as name:
                    if self.allowed():
                        self._view(artifact, Path(name))
        except Exception as exc:
            if self.allowed():
                # Do not log exception text, child output, or answer contents.
                logging.getLogger(__name__).warning('Offline visual failed (%s)', type(exc).__name__)
                self.publish(self, None)

    def _view(self, artifact, snapshot):
        viewer = Viewer(snapshot, self.node, self.allowed)
        try:
            frame = viewer.request('load', width=self.width, body=self.body, **artifact)
            while self.allowed():
                self.publish(self, frame)
                while self.allowed():
                    if viewer.process.poll() is not None:
                        raise ConnectionError('Visual renderer stopped.')
                    try:
                        command, args = self.commands.get(timeout=.06)
                        break
                    except Empty:
                        continue
                else:
                    return
                frame = viewer.request(command, **args)
        finally:
            viewer.close()
