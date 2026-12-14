"""Desktop-only real player probe. Optional --blind-fear PATH to pinned .website/game.zip."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
from zipfile import ZipFile

from kid_agent.games.files import materialize, snapshot
from kid_agent.player import evdev
from kid_agent.player.launch import player_environment

PAGE = '''<!doctype html><html><head>MARKER<title>Waiting</title></head><body>
<h1>Gamepad probe</h1><input><script>
const trace = [];
function log(s) { trace.push(s); document.title = trace.join(' '); }
for (const type of ['keydown','keyup']) addEventListener(type, e => {
    const n = {Enter:13, Space:32, ArrowRight:39, ArrowUp:38}[e.code];
    log(e.cancelable && e.bubbles && e.which === n && e.keyCode === n &&
        e.key === (n === 32 ? ' ' : e.code) && e.target === document.body ?
        (type === 'keydown' ? '+' : '-') + e.code : 'bad');
});
addEventListener('gamepadconnected', e => {
    const p = navigator.getGamepads()[0];
    log(p === e.gamepad && p.connected && p.index === 0 && p.mapping === 'standard' &&
        p.axes.join() === '0.25,-0.5,0.75,1' && p.buttons.length === 17 &&
        p.buttons[6].value === .25 && p.buttons[7].value === .75 && p.buttons[7].pressed &&
        p.buttons[6].touched && Object.isFrozen(p.buttons[0]) && Object.isFrozen(p.axes) ? 'on' : 'bad');
});
addEventListener('gamepaddisconnected', e => log(!e.gamepad.connected && !navigator.getGamepads()[0] ? 'off' : 'bad'));
setTimeout(() => log(navigator.userActivation?.hasBeenActive || navigator.getGamepads?.()[0] ? 'unexpected' : 'idle'), 150);
</script></body></html>'''


class PipePad:
    """Synthetic normalized frames, using an actual GLib fd watch (including HUP)."""
    def __init__(self, initial):
        self.fd, self.writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.identity = None
        self.current = initial
        self.queue = []

    def state(self):
        return self.current

    def send(self, *frames):
        self.queue.extend(frames)
        os.write(self.writer, b'x')

    def frames(self):
        os.read(self.fd, 128)
        queue, self.queue = self.queue, []
        for self.current in queue:
            yield self.current

    def unplug(self):
        os.close(self.writer)
        self.writer = None

    def close(self):
        os.close(self.fd)
        if self.writer is not None:
            self.unplug()


def exercise(c, mode):
    from .test_gamepad import state
    zero, start, a = evdev.NEUTRAL, state({13: 1}), state({4: 1})
    analog = state({0: .25, 1: -.5, 2: .75, 3: 1, 10: .25, 11: .75})
    title = c.view.get_title
    yield 400
    if mode == 'keys':
        for message in ('Can’t read gamepad', 'No gamepad found'):
            assert c.status.get_label() == message and c.retry and not c.watch
            assert title() == 'idle', title()
            yield 1000
    assert c.playing and c.pad and c.watch, (c.playing, c.loaded, c.watch)
    if mode == 'snake':
        c.pad.send(state({1: -1}), zero)
        yield 160
        def check(view, result):
            assert view.evaluate_javascript_finish(result).to_boolean()
            checked.append(True)
        checked = []
        c.view.evaluate_javascript('snake.dy === -16 && snake.dx === 0', -1, None, None, None, check)
        yield 250
        assert checked
        return
    if mode == 'blind':
        for _ in range(3):
            c.pad.send(start, zero)
            yield 650
        for _ in range(6):
            for x in (.8, -.8):
                c.pad.send(state({0: x, 11: .8}))
                yield 600
        c.pad.send(zero)
        yield 800
        return
    assert title() == 'idle', title()
    c.pad.send(zero)
    if mode == 'keys':
        c.pad.send(start, zero, state({0: 1, 1: -1}), zero, a, state({4: 1, 11: .9}), state({11: .7}))
        expected = 'idle +Enter -Enter +ArrowUp +ArrowRight -ArrowUp -ArrowRight +Space'
        released, again = ' -Space', ' +Enter -Enter'
    else:
        c.pad.send(analog)
        expected, released, again = 'idle on', ' off', ' on'
    yield 250
    assert title() == expected, title()
    c.menu.popup()
    yield 300
    assert not c.playing and c.popover.get_visible() and not c.view.has_focus()
    c.pad.send(zero, start, a)
    yield 180
    expected += released
    assert title() == expected and 'A' in c.buttons.get_label(), (title(), c.buttons.get_label())
    c.done.emit('clicked')
    yield 300
    assert c.playing and c.view.has_focus()
    c.pad.send(a, zero)
    yield 120
    assert title() == expected, title()
    c.pad.send(*([start, zero] if mode == 'keys' else [analog]))
    yield 160
    expected += again
    assert title() == expected, title()
    c.menu.grab_focus()
    yield 200
    assert c.pad is None and not c.watch and not c.retry
    if mode == 'standard':
        expected += released
    assert title() == expected, title()
    c.view.grab_focus()
    yield 180
    c.pad.send(zero, a if mode == 'keys' else analog)
    yield 180
    expected += ' +Space' if mode == 'keys' else ' on'
    assert title() == expected, title()
    c.pad.unplug()
    yield 1300
    expected += released
    assert title() == expected and c.pad and c.watch, title()
    c.pad.send(zero, *([start, zero] if mode == 'keys' else [analog]))
    yield 180
    expected += again
    assert title() == expected, title()
    if mode == 'standard':
        counts = []
        for step in range(300):
            if step % 25 == 0:
                counts.append(len(os.listdir('/proc/self/fd')))
            c.pad.send(*(state({2: i / 100}) for i in range(100)))
            yield 10
            assert len(c.delivery.pending) <= 1
        yield 200
        assert not c.delivery.pending and not c.delivery.busy
        print('Player FD samples:', counts, flush=True)
        assert max(counts[-4:]) <= max(counts[4:8]) + 2
    else:
        c.view.evaluate_javascript("void document.querySelector('input').focus()", -1, None, None, None)
        yield 150
        c.pad.send(a, zero)
        yield 150
        assert title() == expected, title()
    c.view.reload()
    yield 700
    assert c.playing and title() == 'idle' and not c.delivery.controls.armed, title()
    c.pad.send(zero, *([start, zero] if mode == 'keys' else [analog]))
    yield 180
    assert title() == 'idle' + again, title()


def child(mode):
    from kid_agent.player import __main__ as player
    # Test-only instrumentation installed after the real network restriction.
    restrict = player.restrict_network
    passed = []
    def setup():
        restrict()
        import gi
        gi.require_version('Gtk', '4.0')
        from kid_agent.player import controller
        from gi.repository import GLib
        initial = list(evdev.NEUTRAL)
        if mode in ('keys', 'standard'):
            initial[4] = 1
        unavailable = [True, False] if mode == 'keys' else []
        def discover(**_):
            if unavailable:
                return None, unavailable.pop(0)
            return PipePad(tuple(initial)), False
        controller.discover = discover
        class Probe(controller.Controller):
            def __init__(self, *args):
                super().__init__(*args)
                steps = exercise(self, mode)
                def tick():
                    try:
                        GLib.timeout_add(next(steps), tick)
                    except StopIteration:
                        passed.append(self)
                        self.win.close()
                    except Exception:
                        traceback.print_exc()
                        self.win.close()
                    return False
                def ready(*_):
                    if self.loaded:
                        GLib.timeout_add(200, tick)
                        return False
                    return True
                GLib.timeout_add(50, ready)
        controller.Controller = Probe
    player.restrict_network = setup
    result = player.main()
    assert result == 0 and passed
    c = passed[0]
    assert c.closed and not (c.watch or c.pad or c.retry or c.delivery.timer)


def run(mode, files):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        materialize(root / 'game', files)
        env = player_environment()
        env.update(HOME=tmp, PYTHONPATH=str(Path(__file__).resolve().parents[1]),
                   XDG_CONFIG_HOME=tmp + '/config', XDG_DATA_HOME=tmp + '/data',
                   XDG_CACHE_HOME=tmp + '/cache', XDG_STATE_HOME=tmp + '/state')
        with subprocess.Popen([sys.executable, '-m', 'tests.gamepad_probe', str(root / 'game'),
                               'Gamepad probe', mode], cwd=tmp, env=env, stdin=subprocess.PIPE) as p:
            try:
                code = p.wait(timeout=25)
                assert code == 0, mode
            finally:
                if p.poll() is None:
                    p.kill()
        print('PASS:', mode, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blind-fear', type=Path)
    args = parser.parse_args()
    for mode in ('keys', 'standard'):
        marker = '<meta name="kidagent-gamepad" content="standard">' if mode == 'standard' else ''
        run(mode, {'index.html': PAGE.replace('MARKER', marker).encode()})
    run('snake', snapshot(Path(__file__).resolve().parents[1] / 'kid_agent/resources/starters/snake/files'))
    if args.blind_fear:
        digest = hashlib.sha256(args.blind_fear.read_bytes()).hexdigest()
        if digest != '783d996ac00db08244945f520892ce40d18cdd37350706b7d2212cebacb240c9':
            raise ValueError('Expected the pinned public Blind Fear ZIP')
        with ZipFile(args.blind_fear) as archive:
            files = {name: archive.read(name) for name in archive.namelist()}
        files['import-credits.json'] = b'{"source":"https://github.com/js13kGames/blind-fear"}'
        print('Observe Blind Fear: Start, alternating movement and firing, then release.', flush=True)
        run('blind', files)


if __name__ == '__main__':
    if len(sys.argv) == 4 and sys.argv[2] == 'Gamepad probe':
        child(sys.argv[3])
    else:
        main()
