"""Turn-scoped Read aloud control. All UI and media decisions stay on GTK's loop."""
from dataclasses import dataclass
import os
from threading import Event, Thread

from gi.repository import Gio, GLib, Gtk, Pango

from ..learn import speech

NO_PLAYBACK = 'Could not play the audio. Check your sound settings.'


@dataclass(eq=False, frozen=True)
class Preparation:
    key: tuple
    cancel: Event


def player_for(audio):
    if Gtk.check_version(4, 22, 0) is None:
        stream = Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(audio))
        return Gtk.MediaFile.new_for_input_stream(stream), None
    # GTK 4.14–4.20's GStreamer backend only opens GFiles. Use an anonymous
    # Linux memory descriptor (no filesystem or temporary audio file), with
    # the same Gtk.MediaFile controls. Keep it until after clearing the player.
    fd = os.memfd_create('kid-agent-read-aloud', os.MFD_CLOEXEC)
    try:
        with os.fdopen(os.dup(fd), 'wb') as stream:
            stream.write(audio)
        os.lseek(fd, 0, os.SEEK_SET)
        return Gtk.MediaFile.new_for_filename(f'/proc/self/fd/{fd}'), fd
    except BaseException:
        os.close(fd)
        raise


class ReadAloud:
    text_from_spans = staticmethod(speech.spoken_text)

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
        self.job = self.audio = self.cached = self.player = self.fd = None
        self.available = False
        self.signals = []
        self.start_timer = 0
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
        self.audio = self.cached = None

    def _stop(self):
        self.generation += 1
        if self.job is not None:
            self.job.cancel.set()
        self._close_player()
        self._show()

    def _key(self):
        return self.presentation, self.voice(), self.generation

    def tap(self, *_):
        if not self.available or not self.body or not self.button.get_mapped():
            return
        if self.job is not None or self.player is not None:
            self._stop()
            return
        self.generation += 1
        key = self._key()
        if self.cached == key[:2]:
            self._play(key)
            return
        self.audio = self.cached = None
        job = self.job = Preparation(key, Event())
        body = self.body
        self._show('preparing', 'Getting ready…')

        def work():
            try:
                audio, message = speech.prepare(job.key[1], body, job.cancel), ''
            except speech.SpeechError as exc:
                audio, message = None, str(exc)
            except Exception:
                audio, message = None, speech.FAILED
            GLib.idle_add(self._prepared, job, None if job.cancel.is_set() else audio, message)

        try:
            # Reap on normal exit too, without joining on the GTK thread.
            Thread(target=work, name='learn-read-aloud').start()
        except RuntimeError:
            self._prepared(job, None, speech.FAILED)

    def _prepared(self, job, audio, message):
        if self.job is not job:
            return False
        self.job = None
        # Navigation invalidates the key synchronously. Mapping can also
        # change for a transient GTK allocation, without leaving the answer.
        if job.cancel.is_set() or job.key != self._key() or not self.available:
            self._show()
            return False
        if audio is None:
            self._show(message=message or speech.FAILED)
            return False
        self.audio, self.cached = audio, job.key[:2]
        self._play(job.key)
        return False

    def _play(self, key):
        try:
            player, self.fd = player_for(self.audio)
            self.player = player
            for name in ('ended', 'error'):
                self.signals.append(player.connect(f'notify::{name}', self._media_changed, key))
            if player.get_error():
                raise RuntimeError('Audio backend failed.')
            self._show('playing')
            self.start_timer = GLib.timeout_add_seconds(8, self._check_started, player, key)
            player.play()
            self._media_changed(player, None, key)
        except Exception:
            self._close_player()
            self._show(message=NO_PLAYBACK)

    def _check_started(self, player, key):
        self.start_timer = 0
        if player is self.player and key == self._key() and player.get_timestamp() <= 0:
            self._close_player()
            self._show(message=NO_PLAYBACK)
        return False

    def _media_changed(self, player, _prop, key):
        # Defer clearing until outside the backend's notification.
        if player.get_ended() or player.get_error():
            GLib.idle_add(self._finished, player, key)

    def _finished(self, player, key):
        if player is self.player and key == self._key():
            error = player.get_error()
            self._close_player()
            self._show(message=NO_PLAYBACK if error else '')
        return False

    def _close_player(self):
        player, self.player = self.player, None
        if self.start_timer:
            GLib.source_remove(self.start_timer)
            self.start_timer = 0
        try:
            if player is not None:
                for ident in self.signals:
                    player.disconnect(ident)
                player.pause()
                player.clear()
        finally:
            self.signals.clear()
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
