"""Asset/IPC contract and bounded offline worker launcher; no GTK or native inference."""
import hashlib
from importlib.metadata import version
import os
from pathlib import Path
import platform
import re
from selectors import DefaultSelector, EVENT_READ, EVENT_WRITE
import stat
import struct
import subprocess
import sys
from threading import Lock
from time import monotonic

from ..paths import RESOURCES

VOICES = ('zoey', 'easton')
DEFAULT_VOICE = VOICES[0]
CATALOG_IDS = dict(zip(VOICES, ('NbpkqMVS3CJeq2j8', 'LMDIYE0Oa377Qh6Z')))
MAX_TEXT = 32_000  # UTF-16 code units; same bound as a completed Pi answer
REQUEST_LIMIT = MAX_TEXT * 3 + max(map(len, VOICES)) + 1  # worst-case UTF-8 bytes
RATE = 24_000
SAMPLE_BYTES = 2
FRAME_BYTES = RATE * SAMPLE_BYTES * 80 // 1000
START_BYTES = 2 * FRAME_BYTES
SLOW_START_BYTES = 16 * FRAME_BYTES  # 1.28 s, a later native Phonon chunk
SLOW_FRAME_GAP = .050
MAX_PCM = 5 * 60 * RATE * SAMPLE_BYTES
# Magic, version, channels, signed sample bits, byte order ('L'), sample rate.
PCM_HEADER = struct.pack('<4sBBBBI', b'KPCM', 1, 1, 16, ord('L'), RATE)
# Unsigned LE byte length followed by PCM. A zero length marks the end and
# is followed by the total PCM byte count, then EOF.
PCM_COUNT = struct.Struct('<I')
WAV_HEADER = struct.Struct('<4sI4s4sIHHIIHH4sI')
WATCHDOG = 180
PACKAGE_ROOT = Path(__file__).resolve().parents[2]
BUNDLE = RESOURCES / 'vendor/phonon-40m-en'
CATALOG = 'catalog/voices.jsonl'
RUNTIME_VERSION = '0.8.1'
ASSETS = (
    ('model.q8.gguf', 74_553_568, 'f6acc8f43cb296be31341b4428a6f01b6402659cd0039b624c4aea224936cf95'),
    ('config.json', 4634, '3e89e90b9e7ae5a74c6b4e694960c37fd2ec85906d84adfcc1440c64307aa4f1'),
    ('tokenizer.json', 277967, '691a00068fa7b989f2f3e5ae5daa2d1a5bb319f2d5360deafcfb19a8bb6e7936'),
    (CATALOG, 614, 'ba682ed1c67c776939f24255667092741349912c5bddf0b71058ca2af2123165'),
    (f'catalog/voices/{CATALOG_IDS["zoey"]}.safetensors', 256136, '97c7f8c253413574406ab80dd23f49c3ebb2517163b00a9bf86b9c4cf43e7e23'),
    (f'catalog/voices/{CATALOG_IDS["easton"]}.safetensors', 256136, '45c582673cb20edb04ddcca2b5a8865ddfb0a82599efadb269021e87d20fbdd4'),
)
# Linux exposes AVX only when the kernel can save the extended register state.
_X86_V3 = frozenset('cx16 lahf_lm popcnt pni ssse3 sse4_1 sse4_2 avx avx2 bmi1 bmi2 f16c fma abm movbe xsave'.split())
_DECORATION = re.compile(r'[\U0001f000-\U0001faff\U000e0020-\U000e007f\u200d\u20e3\ufe0e\ufe0f'
                         r'\u2600-\u2604\u2614\u2615\u263a\u2605\u2606\u2665\u267b\u26a0\u26a1'
                         r'\u26bd\u26be\u2705\u2728\u2744\u274c\u2764\u2b50]')
_CITE = re.compile(r'[ \t]*\[\d{1,3}(?:\s*[,–-]\s*\d{1,3})*\]')
_URL = re.compile(r'\b(?:https?://|www\.)[^\s<>]+', re.I)
_RULE = re.compile(r'(?:[-_*―─][ \t]*){3,}')
_NON_BODY = frozenset(('references', 'sources', 'picture credit', 'picture credits', 'image credits', 'explore next'))

FAILED = 'Could not prepare this answer to read aloud.'
UNSUPPORTED = 'Read aloud is not supported on this computer.'
MISSING = 'Read-aloud files are missing or damaged.'
TIMEOUT = 'Reading this answer aloud took too long to prepare.'
TOO_LONG = 'This answer is too long to read aloud.'
# Worker exit statuses carry only a fixed reason, never answer text or diagnostics.
WORKER_ERRORS = {2: UNSUPPORTED, 3: MISSING, 4: TOO_LONG}


class SpeechError(ValueError):
    pass


def spoken_text(spans):
    """Use visible body spans only; ignore decoration and separate attribution sections."""
    lines, chunks, heading, skip = [], [], False, False

    def finish():
        nonlocal skip
        raw = ''.join(piece for piece, _ in chunks)
        value = _DECORATION.sub('', _CITE.sub('', _URL.sub('', raw)))
        line = ' '.join(value.lstrip(' \t•').split())
        # Learn also emits standalone labels like “🫧 Why it floats” or
        # “**Why it floats**” as paragraphs, without a Markdown heading tag.
        label = (not raw.lstrip().startswith('•') and 0 < len(line.split()) <= 12
                 and (_DECORATION.match(raw.lstrip()) or all('strong' in tags for piece, tags in chunks
                                                            if _DECORATION.sub('', piece).strip())))
        non_body = line.rstrip(':').casefold() in _NON_BODY
        is_heading = heading or label or non_body
        if is_heading and line:
            skip = non_body
        if line and not skip and not _RULE.fullmatch(line):
            if is_heading and not line.rstrip("\"'”’)]}").endswith(('.', '?', '!', '…')):
                line = line.rstrip(':;,').rstrip() + '.'
            lines.append(line)

    for value, tags in spans:
        for i, piece in enumerate(value.split('\n')):
            if i:
                finish()
                chunks, heading = [], False
            if piece:
                chunks.append((piece, tags))
                heading |= 'heading' in tags
    finish()
    result = '\n'.join(lines)
    return result if any(char.isalnum() for char in result) else ''


def can_load(arch=None, cpuinfo=Path('/proc/cpuinfo')):
    arch = platform.machine() if arch is None else arch
    if sys.platform != 'linux':
        return False
    if arch == 'aarch64':
        return True
    if arch != 'x86_64':
        return False
    try:
        flags = [frozenset(line.partition(':')[2].split()) for line in cpuinfo.read_text().splitlines()
                 if line.partition(':')[0].strip() == 'flags']
    except OSError:
        return False
    return bool(flags) and all(_X86_V3 <= row for row in flags)


def verify_bundle(root=None):
    root = BUNDLE if root is None else root
    if any(path.is_symlink() for path in (root, root / 'catalog', root / 'catalog/voices')):
        raise ValueError('Linked Phonon bundle directory.')
    for name, size, digest in ASSETS:
        try:
            fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_size != size
                        or hashlib.file_digest(stream, 'sha256').hexdigest() != digest):
                    raise ValueError(f'Bundled Phonon file does not match: {name}')
        except OSError as exc:
            raise ValueError(f'Bundled Phonon file is unavailable: {name}') from exc
    return root


def check_bundle():
    verify_bundle()
    if sys.platform == 'linux' and platform.machine() in ('x86_64', 'aarch64') and version('ptts') != RUNTIME_VERSION:
        raise ValueError('Incorrect Phonon runtime version.')


def valid_request(voice, text):
    return (voice in VOICES and bool(text.strip()) and '\0' not in text
            and len(text.encode('utf-16-le')) <= MAX_TEXT * 2)


def wav_header(pcm_size):
    return WAV_HEADER.pack(b'RIFF', pcm_size + 36, b'WAVE', b'fmt ', 16, 1, 1, RATE, RATE * 2, 2, 16,
                           b'data', pcm_size)


class Recording:
    """One growing PCM copy. The worker only appends; GTK owns completion and playback."""

    def __init__(self):
        self._pcm = bytearray()
        self._lock = Lock()
        self._first_at = None
        self._start_bytes = START_BYTES
        self.complete = False

    def append(self, frame):
        with self._lock:
            end = len(self._pcm) + len(frame)
            if end > MAX_PCM:
                raise SpeechError(TOO_LONG)
            if self._first_at is None:
                self._first_at = monotonic()
            elif len(self._pcm) < START_BYTES <= end and monotonic() - self._first_at > SLOW_FRAME_GAP:
                self._start_bytes = SLOW_START_BYTES
            self._pcm.extend(frame)

    def status(self):
        with self._lock:
            size = len(self._pcm)
            return size, bool(size and (self.complete or size >= self._start_bytes))

    def read(self, start, end):
        with self._lock:
            return bytes(memoryview(self._pcm)[start:end])

    def wav(self):
        if not self.complete:
            raise SpeechError(FAILED)
        return wav_header(len(self._pcm)) + self._pcm


class _Frames:
    """Incremental parser; only a single pipe read and an incomplete record are buffered."""

    def __init__(self):
        self.pending = bytearray()
        self.header = False
        self.short = b''
        self.total = 0
        self.ended = False

    def feed(self, block):
        self.pending.extend(block)
        if not self.header:
            if len(self.pending) < len(PCM_HEADER):
                return
            if self.pending[:len(PCM_HEADER)] != PCM_HEADER:
                raise SpeechError(FAILED)
            del self.pending[:len(PCM_HEADER)]
            self.header = True

        field = PCM_COUNT.size
        while self.pending:
            if self.ended:
                raise SpeechError(FAILED)
            if len(self.pending) < field:
                return
            size, = PCM_COUNT.unpack_from(self.pending)
            if size == 0:
                if len(self.pending) < 2 * field:
                    return
                total, = PCM_COUNT.unpack_from(self.pending, field)
                if not total or total != self.total or len(self.pending) != 2 * field:
                    raise SpeechError(FAILED)
                self.pending.clear()
                self.ended = True
                if self.short:
                    yield self.short
                return
            if size > FRAME_BYTES or size % SAMPLE_BYTES or self.short:
                raise SpeechError(FAILED)
            if self.total + size > MAX_PCM:
                raise SpeechError(TOO_LONG)
            if len(self.pending) < field + size:
                return
            pcm = bytes(self.pending[field:field + size])
            del self.pending[:field + size]
            self.total += size
            if size == FRAME_BYTES:
                yield pcm
            else:
                self.short = pcm  # a short frame is valid only as the last frame


def _exchange(process, request, cancel, deadline, on_pcm):
    """Bound both pipes without writing to disk or allocating for an unlimited child reply."""
    frames = _Frames()
    pending = memoryview(request)
    with DefaultSelector() as selector:
        for pipe, mode in ((process.stdin, EVENT_WRITE), (process.stdout, EVENT_READ)):
            os.set_blocking(pipe.fileno(), False)
            selector.register(pipe, mode)
        while selector.get_map():
            if cancel.is_set():
                return False
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise SpeechError(TIMEOUT)
            for key, mode in selector.select(min(.05, remaining)):
                if mode == EVENT_WRITE:
                    try:
                        pending = pending[os.write(key.fd, pending[:65536]):]
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        pending = pending[len(pending):]
                    if not pending:
                        selector.unregister(key.fileobj)
                        process.stdin.close()
                    continue
                try:
                    block = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not block:
                    selector.unregister(key.fileobj)
                    continue
                for pcm in frames.feed(block):
                    if cancel.is_set():
                        return False
                    if monotonic() >= deadline:
                        raise SpeechError(TIMEOUT)
                    on_pcm(pcm)
    # The pipe can close before the child has exited. Keep cancel/deadline active.
    while not cancel.is_set():
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise SpeechError(TIMEOUT)
        try:
            code = process.wait(timeout=min(.05, remaining))
        except subprocess.TimeoutExpired:
            continue
        if code:
            raise SpeechError(WORKER_ERRORS.get(code, FAILED))
        if not frames.ended:
            raise SpeechError(FAILED)
        return not cancel.is_set()
    return False


def stream(voice, text, cancel, on_pcm):
    """Run off GTK; on_pcm must not block. True means validated EOS, EOF and clean exit.

    False means cancelled. SpeechError can follow a previously delivered prefix.
    """
    if cancel.is_set():
        return False
    if not valid_request(voice, text):
        raise SpeechError(TOO_LONG)
    if not can_load():
        raise SpeechError(UNSUPPORTED)
    request = (voice + '\n' + text).encode('utf-8')
    env = dict(HOME='/nonexistent', XDG_CACHE_HOME='/nonexistent', HF_HUB_OFFLINE='1',
               LANG='C.UTF-8', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    deadline = monotonic() + WATCHDOG
    with subprocess.Popen([sys.executable, '-BEs', '-m', 'kid_agent.learn.speech_worker'],
                          cwd=PACKAGE_ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as worker:
        try:
            return _exchange(worker, request, cancel, deadline, on_pcm)
        finally:
            if worker.poll() is None:
                worker.kill()
