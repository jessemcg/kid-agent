"""Document opt-in, compatibility controls and bounded WebKit delivery."""
from collections import deque
from html.parser import HTMLParser
import json
import time

from .evdev import NEUTRAL


class _Mode(HTMLParser):
    # Ignore apparent declarations inside raw text and inert content.
    CDATA_CONTENT_ELEMENTS = ('script', 'style', 'textarea', 'title', 'xmp', 'iframe', 'noembed', 'noscript')

    def __init__(self):
        super().__init__()
        self.markers = []
        self.templates = 0

    def handle_starttag(self, tag, attrs):
        if tag == 'template':
            self.templates += 1
        if tag == 'meta' and not self.templates and any(
                k == 'name' and (v or '').strip().lower() == 'kidagent-gamepad' for k, v in attrs):
            self.markers.append(len(attrs) == 2 and dict(attrs) == {'name': 'kidagent-gamepad', 'content': 'standard'})

    def handle_endtag(self, tag):
        if tag == 'template' and self.templates:
            self.templates -= 1


def standard_mode(html):
    parser = _Mode()
    try:
        parser.feed(html.decode('utf-8'))
        parser.close()
    except (ValueError, AssertionError):
        return False
    return parser.markers == [True]


class Controls:
    def __init__(self, standard):
        self.standard = standard
        self.reset()

    def reset(self):
        self.armed = False
        self.sources = (False,) * 5
        self.last = NEUTRAL if self.standard else (0,) * 6
        self.exposed = False

    def update(self, state):
        x, y, _, _, *b = state
        # A little trigger noise at rest must neither block arming nor keep
        # activating WebKit after a release. Stick drift is filtered by Pad.
        for i in range(4, 8):
            if b[i] < .02:
                b[i] = 0
        if not self.armed:
            self.armed = not any(state[:4]) and not any(b)
            return None
        if self.standard:
            output = (*state[:4], *b)
        else:
            self.sources = tuple(v > .35 if held else v >= .5
                                 for held, v in zip(self.sources, (-y, y, -x, x, b[7])))
            output = tuple(int(held or button) for held, button in
                           zip(self.sources, (*b[12:16], b[0]))) + (b[9],)
        if output == self.last:
            return None
        edge = (not self.standard or not self.exposed or
                any((a >= .5) != (b >= .5) for a, b in zip(output[4:], self.last[4:])))
        self.last = output
        self.exposed = True
        return output, edge


class Delivery:
    """One asynchronous evaluation, at most 16 pending edges and one motion timer."""
    def __init__(self, view, standard, glib):
        self.view, self.glib = view, glib
        self.controls = Controls(standard)
        self.pending = deque()
        self.timer = 0
        self.busy = self.closed = False
        self.sent = ()
        self.next_motion = 0

    def input(self, state):
        if self.closed:
            return
        if len(state) != 21 or any(type(v) not in (int, float) or not (-1 if i < 4 else 0) <= v <= 1
                                   for i, v in enumerate(state)):
            raise ValueError('invalid gamepad snapshot')
        change = self.controls.update(state)
        if change is None:
            return
        if self.pending and not self.pending[-1][1]:
            self.pending.pop()  # a newer snapshot includes the latest axes
        if len(self.pending) >= 16:
            self.reset()
            return
        self.pending.append(change)
        self.pump()

    def reset(self, *, unload=False):
        self.controls.reset()
        self.pending.clear()
        self.cancel_timer()
        if unload:
            self.sent = ()
        if self.sent and not self.closed:
            self.pending.append(((), True))
            self.pump()

    def close(self):
        self.closed = True
        self.reset(unload=True)

    def cancel_timer(self):
        if self.timer:
            self.glib.source_remove(self.timer)
            self.timer = 0

    def wake(self):
        self.timer = 0
        self.pump()
        return False

    def pump(self):
        if self.busy or not self.pending or self.closed:
            return
        values, edge = self.pending[0]
        if not edge and values == self.sent:
            self.pending.popleft()
            self.cancel_timer()
            return
        now = time.monotonic()
        if not edge and now < self.next_motion:
            if not self.timer:
                self.timer = self.glib.timeout_add(int(1000 * (self.next_motion - now)) + 1, self.wake)
            return
        self.cancel_timer()
        self.pending.popleft()
        self.next_motion = now + 1 / 60
        self.busy = True
        self.sent = values if self.controls.standard or any(values) else ()
        script = 'void window.__kidPad(' + json.dumps(values, allow_nan=False) + ')'
        self.view.evaluate_javascript(script, -1, None, None, None, self.finished)

    def finished(self, view, result):
        self.busy = False
        try:
            view.evaluate_javascript_finish(result)
        except self.glib.Error:
            self.reset()
        self.pump()
