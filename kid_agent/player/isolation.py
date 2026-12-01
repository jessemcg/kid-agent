"""Kernel network backstop: no non-Unix sockets in player or descendants."""
import ctypes as c
import errno
import os
import socket


class Comparison(c.Structure):
    _fields_ = [('arg', c.c_uint), ('op', c.c_int), ('a', c.c_uint64), ('b', c.c_uint64)]


def restrict_network():
    if not os.path.isdir('/proc/self/fd'):
        raise RuntimeError('Cannot check player network descriptors.')
    for fd in os.listdir('/proc/self/fd'):
        try:
            if os.readlink(f'/proc/self/fd/{fd}').startswith('socket:'):
                os.close(int(fd))
        except FileNotFoundError:
            pass
    sec = c.CDLL('libseccomp.so.2')
    sec.seccomp_init.argtypes = [c.c_uint32]
    sec.seccomp_init.restype = c.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    sec.seccomp_rule_add_array.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(Comparison)]
    sec.seccomp_load.argtypes = sec.seccomp_release.argtypes = [c.c_void_p]
    ctx = sec.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError('Cannot initialize seccomp.')
    try:
        def deny(name, *comparisons):
            sysno = sec.seccomp_syscall_resolve_name(name)
            array = (Comparison * len(comparisons))(*comparisons) if comparisons else None
            if sysno < 0 or sec.seccomp_rule_add_array(ctx, 0x00050000 | errno.EPERM, sysno, len(comparisons), array):
                raise RuntimeError('Cannot configure player network isolation.')

        # Bubblewrap needs a route-netlink socket to initialize loopback in its
        # network namespace. Netlink is kernel IPC; it cannot send IP payloads.
        # Socket domain is an int; compare its low 32 bits as the kernel does.
        for domain in range(65):
            if domain not in (socket.AF_UNIX, socket.AF_NETLINK):
                deny(b'socket', Comparison(0, 7, 0xffffffff, domain))  # MASKED_EQ
        deny(b'socket', Comparison(0, 6, 64, 0))  # GT (also rejects huge domains)
        deny(b'socket', Comparison(0, 4, socket.AF_NETLINK, 0), Comparison(2, 1, 0, 0))
        deny(b'socketpair', Comparison(0, 1, socket.AF_UNIX, 0))
        for name in (b'io_uring_setup', b'io_uring_enter', b'io_uring_register'):
            deny(name)
        if sec.seccomp_load(ctx):
            raise RuntimeError('Cannot enforce player network isolation.')
    finally:
        sec.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family):
                raise RuntimeError('Player network isolation did not take effect.')
        except PermissionError:
            pass
