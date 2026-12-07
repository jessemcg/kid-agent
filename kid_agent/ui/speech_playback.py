"""One nonblocking appsrc producer, driven by ReadAloud's GTK timer."""
from threading import Event, Thread
from time import monotonic

from ..learn.speech import FRAME_BYTES, RATE, SAMPLE_BYTES

PUMP_MS = 10
START_TIMEOUT = 8
QUEUE_BYTES = 3 * FRAME_BYTES  # exactly 240 ms, excluding downstream device buffers
LOW_BYTES = RATE * SAMPLE_BYTES * 60 // 1000
REFILL_BYTES = 6 * FRAME_BYTES  # 480 ms beyond the paused position


class DirectUnavailable(RuntimeError):
    """No direct pipeline could be built, and no playback has been attempted."""


class Registry:
    """Prime only the optional Gst registry, once, off GTK and before the first tap."""

    def __init__(self):
        self.started = False
        self.ready = Event()
        self.gst = None

    def prime(self):
        if not self.started:
            self.started = True
            try:
                Thread(target=self._load, name='learn-audio-registry', daemon=True).start()
            except RuntimeError:
                self.ready.set()

    def _load(self):
        try:
            import gi
            gi.require_version('Gst', '1.0')
            from gi.repository import Gst
            ok, _ = Gst.init_check(None)
            if ok and all(Gst.ElementFactory.find(name) for name in
                          ('appsrc', 'audioconvert', 'audioresample', 'autoaudiosink')):
                self.gst = Gst
        except (ImportError, ValueError, RuntimeError):
            pass  # Older installations can still use GTK's media backend.
        finally:
            self.ready.set()


registry = Registry()


def default_sink(gst):
    return gst.ElementFactory.make('autoaudiosink')


class StreamPlayer:
    def __init__(self, gst, recording):
        self.gst = gst
        self.recording = recording
        self.sent = self.position = self.stalls = 0
        self.refilling = self.eos = False
        self.pipeline = gst.Pipeline.new(None)
        self.source = gst.ElementFactory.make('appsrc')
        convert = gst.ElementFactory.make('audioconvert')
        resample = gst.ElementFactory.make('audioresample')
        self.sink = default_sink(gst)
        elements = (self.source, convert, resample, self.sink)
        if self.pipeline is None or any(element is None for element in elements):
            raise DirectUnavailable
        self.source.set_property('caps', gst.Caps.from_string(
            f'audio/x-raw,format=S16LE,layout=interleaved,rate={RATE},channels=1'))
        for name, value in (('format', gst.Format.TIME), ('block', False), ('max-bytes', QUEUE_BYTES),
                            ('emit-signals', False)):
            self.source.set_property(name, value)
        for element in elements:
            self.pipeline.add(element)
        if not all(a.link(b) for a, b in zip(elements, elements[1:])):
            raise DirectUnavailable
        self.bus = self.pipeline.get_bus()

    def _state(self, state):
        if self.pipeline.set_state(state) == self.gst.StateChangeReturn.FAILURE:
            raise RuntimeError('Audio sink state change failed.')

    def play(self):
        size, _ = self.recording.status()
        self._fill(size)
        self.deadline = monotonic() + START_TIMEOUT
        self._state(self.gst.State.PLAYING)
        # autoaudiosink substitutes a fake sink when it cannot open a device.
        # It has selected its child on the synchronous NULL -> READY step.
        if isinstance(self.sink, self.gst.Bin) and self.sink.get_by_name('fake-audio-sink') is not None:
            raise RuntimeError('No audio device.')

    def _fill(self, size):
        gst = self.gst
        # The downstream thread may drain this queue, but only this pump pushes.
        room = QUEUE_BYTES - self.source.get_property('current-level-bytes')
        budget = min(room, size - self.sent)
        while budget > 0:
            count = min(budget, FRAME_BYTES)
            end = self.sent + count
            pcm = self.recording.read(self.sent, end)
            buf = gst.Buffer.new_wrapped(pcm)
            buf.offset, buf.offset_end = self.sent // SAMPLE_BYTES, end // SAMPLE_BYTES
            buf.pts = buf.offset * gst.SECOND // RATE
            buf.duration = buf.offset_end * gst.SECOND // RATE - buf.pts
            if self.source.emit('push-buffer', buf) != gst.FlowReturn.OK:
                raise RuntimeError('Audio queue rejected PCM.')
            self.sent = end
            budget -= count
        if self.recording.complete and self.sent == size and not self.eos:
            if self.source.emit('end-of-stream') != gst.FlowReturn.OK:
                raise RuntimeError('Audio queue rejected EOS.')
            self.eos = True

    def poll(self):
        """Return True only after sink drain. Pause without flushing or seeking on a stall."""
        gst = self.gst
        message = self.bus.pop_filtered(gst.MessageType.ERROR | gst.MessageType.EOS)
        if message:
            if message.type == gst.MessageType.ERROR or not self.eos:
                raise RuntimeError('Audio output failed.')
            return True

        size, _ = self.recording.status()
        complete = self.recording.complete
        ok, position = self.pipeline.query_position(gst.Format.TIME)
        if ok and position > 0:
            played = min(self.sent, position * RATE // gst.SECOND * SAMPLE_BYTES)
            if played > self.position:
                self.position = played
                self.deadline = monotonic() + START_TIMEOUT
        if self.refilling:
            if not complete and (self.stalls > 1 or size - self.position < REFILL_BYTES):
                return False
            self._fill(size)
            self.deadline = monotonic() + START_TIMEOUT
            self._state(gst.State.PLAYING)
            self.refilling = False
        else:
            if monotonic() >= self.deadline:
                raise RuntimeError('Audio output is not advancing.')
            if self.position and not complete and size - self.position <= LOW_BYTES:
                self._state(gst.State.PAUSED)
                self.refilling = True
                self.stalls += 1
            else:
                self._fill(size)
        return False

    def close(self):
        # Going to NULL flushes appsrc and the device. No pump runs concurrently.
        self.pipeline.set_state(self.gst.State.NULL)
