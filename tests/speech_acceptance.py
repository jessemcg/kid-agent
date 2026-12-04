"""Actual offline Phonon 40M and muted GTK media with a synthetic Learn answer."""
import argparse
from contextlib import ExitStack
from dataclasses import replace
from hashlib import sha256
import io
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from time import monotonic
import traceback
from unittest.mock import patch
import wave

from kid_agent.__main__ import modules

QUESTION = 'Why does the Moon seem to change shape even from the same place on Earth each night?'
ANSWER = ('# 🌙 Moon phases\n\nThe Sun shines on half of the Moon. As the Moon goes around Earth, we see '
          'a different amount of its lit side. A full cycle takes about **29.5 days**. The Moon does not make its own light.')
SOURCE = {'title': 'Fixture source', 'url': 'https://example.invalid/fixture'}
PHOTO = dict(title='Moon.png', alt='Fixture Moon illustration', credit='Fixture Artist',
             license='CC BY 4.0', source='https://example.invalid/fixture-image')


def run(*, show=False, dark=False, no_media=False, tiled=False):
    modules()
    from gi.repository import Adw, GdkPixbuf, Gio, GLib, Gtk
    from kid_agent.learn import speech, wikimedia
    from kid_agent.ui import learn, read_aloud
    from kid_agent.ui.window import App, Window

    with ExitStack() as scope:
        root = Path(scope.enter_context(TemporaryDirectory(prefix='ka-phonon-')))
        scope.enter_context(patch.dict(os.environ, {'HOME': str(root), **{
            f'XDG_{name}_HOME': str(root / name.lower()) for name in ('CONFIG', 'DATA', 'CACHE', 'STATE')}}))
        forbidden = [scope.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
                     for obj, name in ((learn, 'generate'), (learn, 'find_picture'), (wikimedia, 'api'))]
        create_player, prepare = read_aloud.player_for, speech.prepare
        wavs, timings, workers = [], [], []
        start = monotonic()

        def observe(voice, body, cancel):
            workers.append(voice)
            assert QUESTION not in body and '29.5 days' in body and SOURCE['title'] not in body
            return prepare(voice, body, cancel)

        def muted_player(audio):
            speech.validate_wav(audio)
            with wave.open(io.BytesIO(audio), 'rb') as wav:
                assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (24_000, 1, 2)
                assert max(abs(x) for (x,) in struct.iter_unpack('<h', wav.readframes(wav.getnframes()))) > 100
                timings.append((round(monotonic() - tapped, 2), wav.getnframes() / wav.getframerate()))
            wavs.append(audio)
            player, fd = create_player(audio)
            player.set_muted(True)
            return player, fd

        scope.enter_context(patch.object(speech, 'prepare', observe))
        scope.enter_context(patch.object(read_aloud, 'player_for', muted_player))
        init = Window.__init__

        def compact_window(window, app):
            Gtk.Settings.get_default().props.gtk_font_name = 'Sans 16'
            Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK if dark else Adw.ColorScheme.FORCE_LIGHT)
            init(window, app)
            # The isolated X11 fixture has 5 px of GTK window margins per side.
            window.set_default_size(*((320, 405) if tiled else (330, 415)))

        scope.enter_context(patch.object(Window, '__init__', compact_window))
        app = App()
        app.set_application_id('com.mcglaw.KidAgentSpeechFixture')
        app.set_flags(Gio.ApplicationFlags.NON_UNIQUE)
        state, result, tapped = 0, 1, start

        def done(window):
            window.quit()
            app.quit()
            return False

        def tick():
            nonlocal state, result, tapped
            try:
                assert monotonic() - start < 70, f'Speech test timed out in state {state}'
                w = app.get_active_window()
                if not w:
                    return True
                c, action = w.learn.conversation, w.learn.read_aloud
                if state == 0:
                    w.set_title('Kid Agent — Phonon speech fixture')
                    turn = c.start(QUESTION)
                    c.render(turn, ANSWER, sources=(SOURCE,), choices=('What makes a shadow?',))
                    state = 1
                elif state == 1 and action.button.get_mapped() and action.button.get_width() > 0:
                    if c.answer.get_width() == 0:
                        return True
                    assert not action.job and not workers and not wavs
                    if not tiled:
                        assert (w.get_width(), w.get_height()) == (320, 405), (w.get_width(), w.get_height())
                        assert c.compact and c.narrow_picture
                    _, control = action.button.compute_bounds(c.card)
                    _, question = c.question.compute_bounds(c.card)
                    _, prose = c.answer.compute_bounds(c.card)
                    assert question.get_x() + question.get_width() <= control.get_x()
                    assert abs(question.get_y() - control.get_y()) < 6
                    assert prose.get_y() >= question.get_y() + question.get_height()
                    assert abs(prose.get_x() + prose.get_width() - control.get_x() - control.get_width()) <= 2
                    w.set_focus_visible(True)
                    assert action.button.grab_focus()
                    assert action.button.get_state_flags() & Gtk.StateFlags.FOCUS_VISIBLE
                    assert action.button.get_tooltip_text() == 'Read aloud'
                    if show:
                        result = 0
                        return False  # keep the disposable window open for desktop inspection
                    tapped = monotonic()
                    assert action.button.activate()
                    state = 2
                elif state == 2 and no_media:
                    if action.feedback.get_label() in ('', 'Getting ready…'):
                        return True
                    assert action.feedback.get_label() == read_aloud.NO_PLAYBACK
                    assert c.references.get_sensitive() and c.send_button.get_sensitive()
                    print('PASS: missing GTK media backend leaves Answer and Ask usable.', flush=True)
                    result = 0
                    return done(w)
                elif state == 2:
                    assert action.feedback.get_label() in ('', 'Getting ready…'), action.feedback.get_label()
                    if action.player is not None and action.player.get_timestamp() > 0:
                        pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 440, 210)
                        pix.fill(0x587599ff)
                        current = action.player
                        assert c.show_picture(c.displayed, PHOTO, pix)
                        assert action.player is current and action.button.get_mapped()
                        assert PHOTO['credit'] in c.reference_list.get_last_child().get_label()
                        state = 3
                elif state == 3 and action.player is None:
                    assert not action.feedback.get_visible(), action.feedback.get_label()
                    tapped = monotonic()
                    action.button.emit('clicked')
                    assert wavs[0] is wavs[1] and workers == ['zoey']
                    state = 4
                elif state == 4 and action.player and action.player.get_timestamp() > 0:
                    action.button.emit('clicked')
                    assert action.player is None and action.audio is wavs[0]
                    w.set_preferences(replace(w.preferences, learn_voice='easton'))
                    assert action.audio is None
                    tapped = monotonic()
                    action.button.emit('clicked')
                    state = 5
                elif state == 5 and action.player and action.player.get_timestamp() > 0:
                    state = 6
                elif state == 6 and action.player is None:
                    assert not action.feedback.get_visible(), action.feedback.get_label()
                    assert workers == ['zoey', 'easton'] and sha256(wavs[0]).digest() != sha256(wavs[2]).digest()
                    for mocked in forbidden:
                        mocked.assert_not_called()
                    print(f'PASS: Zoey, worker-free replay and stop, Easton; (tap-to-media s, WAV s): {timings}', flush=True)
                    result = 0
                    return done(w)
                return True
            except Exception:
                traceback.print_exc()
                if app.get_active_window():
                    return done(app.get_active_window())
                app.quit()
                return False

        GLib.timeout_add(50, tick)
        app.run(['kid-agent-speech-fixture'])
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--show', action='store_true')
    parser.add_argument('--dark', action='store_true')
    parser.add_argument('--no-media', action='store_true', help='Use with GTK_MEDIA=none')
    parser.add_argument('--tiled', action='store_true', help='Do not require exact 320×405 window geometry')
    raise SystemExit(run(**vars(parser.parse_args())))
