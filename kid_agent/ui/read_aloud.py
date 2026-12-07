"""Turn-scoped Read aloud control. All UI and media decisions stay on GTK's loop."""
from dataclasses import dataclass
import os
from threading import Event, Thread
from time import monotonic

from gi.repository import Gio, GLib, Gtk, Pango

from ..learn import speech
from .speech_playback import DirectUnavailable, PUMP_MS, START_TIMEOUT, StreamPlayer, registry

NO_PLAYBACK = 'Could not play the audio. Check your sound settings.'


@dataclass(eq=False, frozen=True)
class Preparation:
    key: tuple
    cancel: Event
    recording: speech.Recording


def player_for(audio):
    if Gtk.check_version(4, 22, 0) is None:
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(audio))
        return Gtk.MediaFile.new_for_input_stream(stream), None
    # GTK 4.14–4.20's GStreamer backend only opens GFiles. Use an anonymous
    # Linux memory descriptor, and keep it until after clearing the player.
    fd = os.memfd_create('kid-agent-read-aloud', os.MFD_CLOEXEC)
    try:
        with os.fdopen(os.dup(fd), 'wb') as stream:
            stream.write(audio)
        os.lseek(fd, 0, os.SEEK_SET)
        return Gtk.MediaFile.new_for_filename(f'/proc/self/fd/{fd}'), fd
    except BaseException:
        os.close(fd)
        raise


class BufferedPlayer:
    def __init__(self, recording):
        self.media, self.fd = player_for(recording.wav())
        self.deadline = monotonic() + START_TIMEOUT

    def play(self):
        self.media.play()

    def poll(self):
        if self.media.get_error():
            raise RuntimeError('GTK audio backend failed.')
        if self.media.get_ended():
            return True
        if monotonic() >= self.deadline and self.media.get_timestamp() <= 0:
            raise RuntimeError('GTK audio output did not start.')
        return False

    def close(self):
        try:
            self.media.pause()
            self.media.clear()
        finally:
            if self.fd is not None:
                os.close(self.fd)


class ReadAloud:
    text_from_spans = staticmethod(speech.spoken_text)
    prime = staticmethod(registry.prime)

    def __init__(self, voice):
        self.voice = voice
        self.button = Gtk.Button(css_classes=['flat'], focusable=True, halign=Gtk.Align.END,
                                 valign=Gtk.Align.START, visible=False)
        self.spinner = Gtk.Spinner()
        self.icon = Gtk.Image.new_from_icon_name('audio-volume-high-symbolic')
        self.face = Gtk.Stack()
        self.face.add_named(self.icon, 'icon')
        self.face.add_named(self.spinner, 'spinner')
        self.button.set_child(self.face)
        self.feedback = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, visible=False,
                                  css_classes=['caption'], accessible_role=Gtk.AccessibleRole.STATUS)
        self.button.connect('clicked', self.tap)
        self.presentation, self.body = None, ''
        self.generation = 0
        self.job = self.cached = self.player = None
        self.available = False
        self.timer = 0
        self._show()

    def bind(self, presentation, body):
        self.invalidate()
        self.presentation, self.body = presentation, body
        self._controls()

    def set_available(self, value):
        self.available = value
        self._controls()

    def _controls(self):
        self.button.set_visible(bool(self.available and self.body))
        self.button.set_sensitive(self.job is None or not self.job.cancel.is_set())

    def _show(self, state='idle', message=''):
        labels = {'idle': 'Read aloud', 'preparing': 'Cancel preparation', 'playing': 'Stop reading'}
        self.face.set_visible_child_name('spinner' if state == 'preparing' else 'icon')
        self.spinner.set_spinning(state == 'preparing')
        self.icon.set_from_icon_name('media-playback-stop-symbolic' if state == 'playing' else 'audio-volume-high-symbolic')
        name = labels[state]
        self.button.set_tooltip_text(name)
        self.button.update_property([Gtk.AccessibleProperty.LABEL], [name])
        self.feedback.set_label(message)
        self.feedback.set_visible(bool(message))
        self._controls()

    def invalidate(self):
        self._stop()
        self.cached = None

    def _stop(self, message=''):
        self.generation += 1
        if self.job is not None:
            self.job.cancel.set()
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        player, self.player = self.player, None
        if player is not None:
            player.close()
        self._show(message=message)

    def _key(self):
        return self.presentation, self.voice(), self.generation

    def tap(self, *_):
        if not self.available or not self.body or not self.button.get_mapped():
            return
        if self.timer or self.job is not None:
            if self.timer:
                self._stop()
            return  # A cancelled worker must be reaped before another tap can start one.
        self.generation += 1
        key = self._key()
        self.buffered = False
        self.prime()
        if self.cached is not None and self.cached[0] == key[:2]:
            recording = self.cached[1]
        else:
            self.cached = None
            recording = speech.Recording()
            job = self.job = Preparation(key, Event(), recording)
            body = self.body

            def work():
                try:
                    ok, message = speech.stream(key[1], body, job.cancel, recording.append), ''
                except speech.SpeechError as exc:
                    ok, message = False, str(exc)
                except Exception:
                    ok, message = False, speech.FAILED
                GLib.idle_add(self._prepared, job, ok, message)

            try:
                # The supervisor also kills/reaps on cancellation; never join on GTK.
                Thread(target=work, name='learn-read-aloud').start()
            except RuntimeError:
                self._prepared(job, False, speech.FAILED)
                return
        self._show('preparing', 'Getting ready…')
        self.timer = GLib.timeout_add(PUMP_MS, self._pump, key, recording)

    def _prepared(self, job, ok, message):
        if self.job is not job:
            return False
        self.job = None
        if job.cancel.is_set() or job.key != self._key() or not self.available:
            self._controls()  # Late completion must not change the current presentation.
        elif ok:
            job.recording.complete = True
            self.cached = job.key[:2], job.recording
        else:
            self._stop(message or speech.FAILED)
        return False

    def _pump(self, key, recording):
        if key != self._key() or not self.available:
            self.timer = 0
            self.invalidate()
            return False
        try:
            if self.player is None:
                _, ready = recording.status()
                if not ready or not registry.ready.is_set():
                    return True
                if registry.gst is not None and not self.buffered:
                    try:
                        self.player = StreamPlayer(registry.gst, recording)
                    except DirectUnavailable:
                        self.buffered = True
                if self.player is None:
                    if not recording.complete:
                        return True
                    self.player = BufferedPlayer(recording)
                self.player.play()  # Once attempted, never fall back to a second playback.
                self._show('playing')
            if not self.player.poll():
                return True
            message = ''
        except Exception:
            message = NO_PLAYBACK
        self.timer = 0
        self._stop(message)
        return False
