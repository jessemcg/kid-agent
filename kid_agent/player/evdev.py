"""Read one Linux gamepad. Linux LP64 input ABI; never grab devices."""
import fcntl
import os
from pathlib import Path
import re
import stat
import struct

EVENT = struct.Struct('@llHHi')
ABS_INFO = struct.Struct('@6i')
KEY, ABS = 1, 3
SOUTH = 0x130
DPAD = (0x220, 0x221, 0x222, 0x223)
STICKS = (0, 1, 3, 4)
HAT = (16, 17)
# Linux gamepad spec (HAT1/HAT2), xpad (Z/RZ), or BRAKE/GAS.
PRESSURE = ((19,), (18,), (21, 2, 10), (20, 5, 9))
NEUTRAL = (0,) * 21


def _get(fd, number, size):
    # _IOR('E', number, size), for x86_64 and aarch64.
    data = bytearray(size)
    fcntl.ioctl(fd, 0x80004500 | size << 16 | number, data)
    return data


def _bits(fd, number, size):
    return int.from_bytes(_get(fd, number, size), 'little')


def _has(bits, code):
    return bool(bits & (1 << code))


def matches(events, keys, axes):
    # Reject relative pointers and mixed keyboard, mouse, tablet or touch nodes.
    if not _has(events, KEY) or _has(events, 2) or not _has(keys, SOUTH):
        return False
    allowed = (0xffff << 0x100 | 0xffffffff << 0x120 | 0xf << 0x220 | 0xffffffff << 0x2c0)
    if keys & ~allowed or axes >> 0x2f:  # ABS_MT_SLOT and multitouch axes
        return False
    return (all(_has(keys, k) for k in DPAD) or
            _has(events, ABS) and any(all(_has(axes, k) for k in pair) for pair in (STICKS[:2], HAT)))


def _capabilities(node):
    def read(name):
        # Sysfs prints big-endian words, with leading zeros omitted per word.
        words = (node / 'device/capabilities' / name).read_text().split()
        return sum(int(word, 16) << (64 * i) for i, word in enumerate(reversed(words)))
    return read('ev'), read('key'), read('abs')


def discover(root=Path('/sys/class/input'), devices=Path('/dev/input'), *, preferred=None):
    try:
        nodes = [p for p in root.iterdir() if re.fullmatch(r'event[0-9]+', p.name)]
    except OSError:
        return None, True
    failed = False
    nodes.sort(key=lambda p: int(p.name[5:]))
    if preferred:
        # The resolved sysfs path includes the kernel input instance, not
        # just a reusable event number. Only prefer a still-present instance.
        previous = root / preferred.name
        if previous in nodes and previous.resolve() == preferred:
            nodes.remove(previous)
            nodes.insert(0, previous)
    for node in nodes:
        fd = None
        try:
            caps = _capabilities(node)
            if not matches(*caps):
                continue
            major, minor = map(int, (node / 'dev').read_text().split(':'))
            driver = (node / 'device/device/driver').resolve().name
            fd = os.open(devices / node.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
            info = os.fstat(fd)
            if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(major, minor):
                raise ValueError('changed device')
            actual = (_bits(fd, 0x20, 8), _bits(fd, 0x21, 96), _bits(fd, 0x23, 8))
            if actual != caps or not matches(*actual):
                raise ValueError('changed capabilities')
            pad = Pad(fd, actual[2], driver == 'xpad')
            pad.identity = node.resolve()
            fd = None  # ownership transferred
            return pad, False
        except (OSError, ValueError, OverflowError, RuntimeError):
            failed = True
        finally:
            if fd is not None:
                os.close(fd)
    return None, failed


class Pad:
    def __init__(self, fd, axes, xpad):
        self.fd = fd
        west, north = (0x133, 0x134) if xpad else (0x134, 0x133)
        self.codes = (SOUTH, 0x131, west, north, 0x136, 0x137, 0x138, 0x139,
                      0x13a, 0x13b, 0x13d, 0x13e, *DPAD, 0x13c)
        supported = set(STICKS + HAT).union(*PRESSURE)
        self.axes = {c for c in supported if _has(axes, c)}
        self.dropped = False
        self.sync()

    def close(self):
        os.close(self.fd)

    def sync(self):
        self.keys = _bits(self.fd, 0x18, 96)
        self.raw, self.ranges = {}, {}
        for code in self.axes:
            value, lo, hi, *_ = ABS_INFO.unpack(_get(self.fd, 0x40 + code, ABS_INFO.size))
            if hi <= lo:
                raise ValueError('empty axis range')
            self.raw[code], self.ranges[code] = value, (lo, hi)

    def fraction(self, code):
        lo, hi = self.ranges[code]
        return max(0, min(1, (self.raw[code] - lo) / (hi - lo)))

    def stick(self, code):
        if code not in self.axes:
            return 0
        v = 2 * self.fraction(code) - 1
        return round(max(0, abs(v) - .15) / .85 * (1 if v > 0 else -1), 4)

    def state(self):
        buttons = [int(_has(self.keys, c)) for c in self.codes]
        for i, options in enumerate(PRESSURE, 4):
            for code in options:
                if code in self.axes:
                    buttons[i] = round(self.fraction(code), 4)
                    break
        for code, i in ((17, 12), (16, 14)):
            value = self.raw.get(code, 0)
            if value:
                buttons[i + (value > 0)] = 1
        return (*map(self.stick, STICKS), *buttons)

    def frames(self):
        data = os.read(self.fd, EVENT.size * 128)
        if not data or len(data) % EVENT.size:
            raise ValueError('incomplete input')
        for _, _, kind, code, value in EVENT.iter_unpack(data):
            if kind > 0x1f or (kind == ABS and code > 0x3f) or (kind == KEY and code > 0x2ff):
                raise ValueError('invalid input code')
            if self.dropped:
                if kind == code == 0:
                    self.sync()
                    self.dropped = False
                    yield self.state()
                    return  # snapshot supersedes the rest of this batch
            elif kind == 0 and code == 3:  # SYN_DROPPED
                self.dropped = True
                yield None
            elif kind == code == 0:  # SYN_REPORT
                yield self.state()
            elif kind == KEY and code in self.codes:
                if value not in (0, 1, 2):
                    raise ValueError('invalid button')
                if value:
                    self.keys |= 1 << code
                else:
                    self.keys &= ~(1 << code)
            elif kind == ABS and code in self.axes:
                self.raw[code] = value
