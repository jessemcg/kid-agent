"""Offline Phonon and muted playback through the real Learn control, with synthetic data."""
import argparse
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
import os
from pathlib import Path
from statistics import median, quantiles
import struct
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from kid_agent.__main__ import modules

QUESTION = 'Why does the Moon seem to change shape?'
ANSWER = ('The Sun shines on half of the Moon. As the Moon goes around Earth, we see '
          'a different amount of its lit side. A full cycle takes about **29.5 days**. '
          'The Moon does not make any light of its own.')
SOURCE = {'title': 'Fixture source', 'url': 'https://example.invalid/fixture'}
PHOTO = dict(title='Moon.png', alt='Fixture Moon illustration', credit='Fixture Artist',
             license='CC BY 4.0', source='https://example.invalid/fixture-image')


def wait(condition, timeout=8):
    from gi.repository import GLib
    context = GLib.MainContext.default()
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        result = condition()
        if result:
            return result
        sleep(.003)
    raise AssertionError(f'Condition timed out: {condition.__name__}')


def pause(seconds):
    deadline = monotonic() + seconds
    wait(lambda: monotonic() >= deadline, timeout=seconds + 1)


def stall_test():
    from kid_agent.learn import speech
    from kid_agent.ui import speech_playback as play

    play.registry.prime()
    assert play.registry.ready.wait(8) and play.registry.gst
    recording = speech.Recording()
    pcm, heard = [], []

    def produce(count):
        for _ in range(count):
            # Distinct non-periodic blocks reveal both skipped and repeated samples.
            block = struct.pack('<h', len(pcm) + 1) * (speech.FRAME_BYTES // 2)
            pcm.append(block)
            recording.append(block)

    def clocked_sink(gst):
        sink = gst.ElementFactory.make('fakesink')
        sink.set_property('sync', True)
        sink.set_property('signal-handoffs', True)
        sink.connect('handoff', lambda _, buffer, pad: heard.append((buffer.pts, buffer.extract_dup(0, buffer.get_size()))))
        return sink

    produce(2)
    with patch.object(play, 'default_sink', clocked_sink):
        player = play.StreamPlayer(play.registry.gst, recording)
    try:
        player.play()

        def poll_until(condition):
            def check():
                player.poll()
                assert player.source.get_property('current-level-bytes') <= play.QUEUE_BYTES
                return condition()
            wait(check, timeout=4)

        poll_until(lambda: player.refilling)
        assert player.stalls == 1
        produce(5)  # 400 ms more, still below the 480 ms cushion
        player.poll()
        assert player.refilling
        produce(2)
        poll_until(lambda: not player.refilling)
        poll_until(lambda: player.refilling)
        assert player.stalls == 2
        produce(16)
        player.poll()
        assert player.refilling, 'A second underrun should wait for synthesis to finish'
        # While paused, no samples should be consumed.
        pause(.05)
        n = len(heard)
        pause(.10)
        assert len(heard) == n
        recording.append(b'\x11\x22')
        pcm.append(b'\x11\x22')
        recording.complete = True
        wait(player.poll)
        assert [pts for pts, _ in heard] == [k * 80_000_000 for k in range(len(pcm))]
        assert [block for _, block in heard] == pcm
        print('PASS: clocked sink, two forced stalls, exact ordered PCM, bounded queue and final drain.', flush=True)
    finally:
        player.close()


def run(*, show=False, dark=False, buffered=False, no_media=False, bad_device=False, benchmark=0, cold_registry=False):
    modules()
    from gi.repository import Adw, GdkPixbuf, Gio, Gtk
    from kid_agent.learn import speech, wikimedia
    from kid_agent.ui import learn, read_aloud, speech_playback as play
    from kid_agent.ui.window import App, Window

    with ExitStack() as scope:
        root = Path(scope.enter_context(TemporaryDirectory(prefix='ka-phonon-')))
        env = {'HOME': str(root), **{f'XDG_{name}_HOME': str(root / name.lower()) for name in
                                     ('CONFIG', 'DATA', 'CACHE', 'STATE')}}
        if cold_registry:
            env['GST_REGISTRY'] = str(root / 'initial-gst-registry.bin')
        if no_media:
            env['GTK_MEDIA'] = 'none'
        scope.enter_context(patch.dict(os.environ, env))
        forbidden = [scope.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
                     for obj, name in ((learn, 'generate'), (learn, 'find_picture'), (wikimedia, 'api'))]
        stream, exchange = speech.stream, speech._exchange
        taps, runs, sinks, wavs, registry_times = [], [], [], [], []

        def observe(voice, body, cancel, on_pcm):
            run = SimpleNamespace(voice=voice, child=None, exited=None, first=None, size=0, digest=sha256())
            runs.append(run)
            assert QUESTION not in body and '29.5 days' in body and SOURCE['title'] not in body
            assert len(body.split()) in (40, 160), len(body.split())

            def pcm(block):
                if run.first is None:
                    for index, (sample,) in enumerate(struct.iter_unpack('<h', block)):
                        if sample:
                            run.first = (run.size // 2 + index) * 1_000_000_000 // speech.RATE
                            break
                run.size += len(block)
                run.digest.update(block)
                on_pcm(block)

            try:
                return stream(voice, body, cancel, pcm)
            finally:
                run.exited = monotonic()

        def observe_child(child, *args):
            runs[-1].child = child
            return exchange(child, *args)

        def muted_sink(gst):
            sink = gst.ElementFactory.make('pulsesink')
            assert sink is not None, 'A local PulseAudio-compatible sink is needed for this acceptance run'
            sink.set_property('mute', True)  # this stream only, not the system sink
            if bad_device:
                sink.set_property('server', f'unix:{root / "missing-pulse-socket"}')
            sinks.append(sink)
            return sink

        create_player = read_aloud.player_for

        def muted_player(audio):
            assert audio == speech.wav_header(len(audio) - 44) + audio[44:]
            wavs.append(audio)
            player, fd = create_player(audio)
            player.set_muted(True)
            return player, fd

        tap = read_aloud.ReadAloud.tap

        def measure_tap(control, *event):
            taps.append(monotonic())  # at the real Learn button handler, not player construction
            return tap(control, *event)

        load = play.registry._load

        def measure_registry():
            start = monotonic()
            load()
            registry_times.append(monotonic() - start)

        scope.enter_context(patch.object(speech, 'stream', observe))
        scope.enter_context(patch.object(speech, '_exchange', observe_child))
        scope.enter_context(patch.object(play, 'default_sink', muted_sink))
        scope.enter_context(patch.object(read_aloud, 'player_for', muted_player))
        scope.enter_context(patch.object(read_aloud.ReadAloud, 'tap', measure_tap))
        scope.enter_context(patch.object(play.registry, '_load', measure_registry))
        if buffered or no_media:
            # Simulate an install without the optional direct backend, not a broken device.
            scope.enter_context(patch.object(read_aloud, 'registry', SimpleNamespace(ready=play.registry.ready, gst=None)))

        app = App()
        app.set_application_id('com.mcglaw.KidAgentSpeechFixture')
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
        app.register()
        app.activate()
        w = app.get_active_window()
        scope.callback(w.quit)
        w.set_title('Kid Agent — Phonon speech fixture')
        w.set_default_size(420, 560)
        c, action = w.learn.conversation, w.learn.read_aloud
        assert len(ANSWER.split()) == 40

        def render(voice='zoey', length=40):
            w.set_preferences(replace(w.preferences, learn_voice=voice))
            turn = c.start(QUESTION)
            c.render(turn, '\n\n'.join([ANSWER] * (length // 40)), sources=(SOURCE,), choices=('What makes a shadow?',))
            wait(lambda: c.displayed is turn and action.button.get_mapped() and action.button.get_width() > 0)

        def click():
            assert action.button.get_mapped() and action.button.get_sensitive()
            action.button.emit('clicked')
            return taps[-1]

        def heard(run):
            def first_sound():
                assert action.feedback.get_label() in ('', 'Getting ready…'), action.feedback.get_label()
                player = action.player
                if player and run.first is not None:
                    if buffered:
                        pos = player.media.get_timestamp() * 1_000
                        ok = pos > 0
                    else:
                        ok, pos = player.sink.query_position(player.gst.Format.TIME)
                    if ok and pos > run.first:
                        return monotonic()
                return None
            return wait(first_sound)

        def idle():
            return action.timer == 0 and action.job is None

        def stop(run):
            player = action.player
            sent = player.sent if player else 0
            tapped = click()
            assert action.player is None
            wait(idle)
            assert run.child.returncode is not None
            assert run.child.stdin.closed and run.child.stdout.closed
            if player:
                assert player.pipeline.get_state(0).state == player.gst.State.NULL and player.sent == sent
                assert not player.source.get_property('current-level-bytes')
            latency = run.exited - tapped
            assert latency <= .250, latency
            return latency

        render()
        wait(lambda: c.answer.get_width() > 0)
        _, button = action.button.compute_bounds(c.card)
        _, question = c.question.compute_bounds(c.card)
        if c.question_header.get_orientation() == Gtk.Orientation.VERTICAL:
            assert question.get_y() + question.get_height() <= button.get_y()
        else:
            assert question.get_x() + question.get_width() <= button.get_x()
        w.set_focus_visible(True)
        assert action.button.grab_focus()
        assert action.button.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE
        assert action.button.get_tooltip_text() == 'Read aloud'
        assert not runs and not sinks and not wavs  # pre-tap: no synthesis or media stream
        if show:
            # Keep the synthetic window available for local desktop inspection. Audio stays muted.
            app.run(['kid-agent-speech-fixture'])
            return
        if not cold_registry:
            wait(lambda: bool(registry_times))

        if bad_device or no_media:
            click()
            wait(idle, timeout=12)
            assert action.feedback.get_label() == read_aloud.NO_PLAYBACK
            assert c.references.get_sensitive() and c.send_button.get_sensitive()
            assert len(runs) == 1 and len(wavs) == int(no_media) and len(sinks) == int(bad_device)
            print('PASS: unavailable audio output is inline, does not retry playback, and leaves Ask and References usable.')
        elif buffered:
            tapped = click()
            run = wait(lambda: runs and runs[-1])
            sound = heard(run)
            assert run.exited and run.exited < sound and len(wavs) == 1 and not sinks
            assert action.cached[1].complete
            click()
            wait(idle)
            click()
            heard(run)
            assert len(runs) == 1 and len(wavs) == 2 and wavs[0] == wavs[1]
            click()
            print(f'PASS: muted GTK compatibility and replay; first sound in {sound - tapped:.3f}s (after worker exit).')
        elif cold_registry:
            render(length=160)
            tapped = click()
            sound = heard(wait(lambda: runs and runs[-1]))
            print(f'Cold plugin registry {registry_times[0]:.3f}s; first tap to muted sink {sound - tapped:.3f}s.')
        elif benchmark:
            results, voices = {}, {}
            for length in (40, 160):
                for voice in speech.VOICES:
                    times = results[(voice, length)] = []
                    for _ in range(benchmark):
                        render(voice, length)
                        count = len(runs)
                        tapped = click()
                        run = wait(lambda: len(runs) > count and runs[-1])
                        sound = heard(run)
                        times.append(sound - tapped)
                        if length == 160:
                            assert not run.exited or sound < run.exited, 'Played only after generation'
                        wait(lambda: action.cached is not None, timeout=15)
                        voices[(voice, length)] = run.digest.digest()
                        click()
                        assert action.player is None and idle()
            assert all(voices[('zoey', length)] != voices[('easton', length)] for length in (40, 160))
            for (voice, length), times in results.items():
                print(f'{voice:6} {length:3} words; first sound seconds: {[round(t, 3) for t in times]}; '
                      f'median {median(times):.3f}, p90 {quantiles(times, n=10, method="inclusive")[-1]:.3f}')
            times = [t for group in results.values() for t in group]
            p90 = quantiles(times, n=10, method='inclusive')[-1]
            print(f'Overall median {median(times):.3f}s, p90 {p90:.3f}s. Every 160-word tap spoke before worker exit.')
            assert median(times) <= .75 and p90 <= 1.0, 'Latency target missed on this host'
        else:
            click()
            before = wait(lambda: runs and runs[-1].child and runs[-1])
            assert action.player is None and action.button.get_tooltip_text() == 'Cancel preparation'
            early = stop(before)
            assert not sinks and action.cached is None

            render(length=160)
            click()
            during = wait(lambda: len(runs) == 2 and runs[-1])
            heard(during)
            assert not during.exited
            player = action.player
            pic = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 440, 210)
            pic.fill(0x587599ff)
            assert c.show_picture(c.displayed, PHOTO, pic)
            assert action.player is player and action.button.get_mapped()
            assert PHOTO['credit'] in c.reference_list.get_last_child().get_label()
            late = stop(during)
            assert action.cached is None

            render('easton')
            click()
            run = wait(lambda: len(runs) == 3 and runs[-1])
            heard(run)
            wait(lambda: action.cached is not None)
            assert action.player and action.button.get_tooltip_text() == 'Stop reading'
            wait(idle, timeout=20)  # worker exit is not playback EOS
            assert not action.feedback.get_visible()
            click()
            heard(run)
            assert len(runs) == 3
            click()
            assert idle() and run.voice == 'easton'
            print(f'PASS: real muted playback, late picture, sink drain and worker-free replay. '
                  f'Stop-to-reap: preparing {early * 1000:.0f} ms, streaming {late * 1000:.0f} ms.')
        for mocked in forbidden:
            mocked.assert_not_called()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dark', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--show', action='store_true')
    mode.add_argument('--stall', action='store_true', help='Use a clocked test sink and force two underruns')
    mode.add_argument('--buffered', action='store_true', help='Exercise real muted Gtk.MediaFile compatibility')
    mode.add_argument('--no-media', action='store_true', help='Simulate no direct and no GTK backend')
    mode.add_argument('--bad-device', action='store_true', help='Use an unavailable audio server for the test stream')
    mode.add_argument('--benchmark', type=int, choices=range(2, 21), metavar='TAPS_PER_CASE')
    mode.add_argument('--cold-registry', action='store_true')
    options = vars(parser.parse_args())
    if options.pop('stall'):
        stall_test()
    else:
        run(**options)
