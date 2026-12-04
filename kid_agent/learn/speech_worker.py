"""One offline Phonon request, one complete WAV; never import GTK here."""
import ctypes
import fcntl
import os
import resource
import sys

from ..player.isolation import restrict_network
from .speech import (CATALOG, CATALOG_IDS, MAX_WAV, RATE, REQUEST_LIMIT, WAV_HEADER, can_load,
                     valid_request, verify_bundle, wav_header)


class OutputLimit(ValueError):
    pass


def synthesize(root, text, voice):
    # Native code runs only after the CPU check and seccomp, in this process.
    import numpy as np
    import ptts

    # The stock CPU stream already runs generation and decoding concurrently.
    # Don't give its tensor operations an additional multicore pool.
    ptts.set_num_threads(1)
    tts = ptts.TTS(str(root), device='cpu', quant='q8', lang='en', voice_catalog=root / CATALOG)
    pcm = bytearray()
    with tts.stream(text, voice=CATALOG_IDS[voice]) as stream:
        if stream.sample_rate != RATE:
            raise ValueError('Unexpected Phonon sample rate.')
        for samples in stream:
            if samples.ndim != 1 or not np.isfinite(samples).all():
                raise ValueError('Invalid Phonon sample data.')
            if WAV_HEADER.size + len(pcm) + samples.size * 2 > MAX_WAV:
                raise OutputLimit
            pcm.extend((np.clip(samples, -1, 1) * 32767).astype('<i2').tobytes())
    if not pcm:
        raise ValueError('Empty Phonon output.')
    return pcm


def main():
    try:
        # A native failure must not leave a core dump containing the answer.
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if ctypes.CDLL(None).prctl(4, 0, 0, 0, 0):  # PR_SET_DUMPABLE
            return 1
        restrict_network()
        if not can_load():
            return 2
        affinity = sorted(os.sched_getaffinity(0))
        os.sched_setaffinity(0, affinity[:3])
        raw = sys.stdin.buffer.read(REQUEST_LIMIT + 1)
        if len(raw) > REQUEST_LIMIT:
            return 4
        voice, sep, text = raw.decode('utf-8').partition('\n')
        if not sep or not valid_request(voice, text):
            return 1
        try:
            root = verify_bundle()
        except ValueError:
            return 3
        with os.fdopen(fcntl.fcntl(sys.stdout.fileno(), fcntl.F_DUPFD_CLOEXEC, 3), 'wb') as output:
            # Native diagnostics must not log request text or contaminate the WAV pipe.
            with open(os.devnull, 'wb') as quiet:
                os.dup2(quiet.fileno(), 1)
                os.dup2(quiet.fileno(), 2)
            pcm = synthesize(root, text, voice)
            output.write(wav_header(len(pcm)))
            output.write(pcm)
    except OutputLimit:
        return 4
    except Exception:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
