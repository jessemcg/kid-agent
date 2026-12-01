import subprocess
import sys
import unittest


class IsolationTests(unittest.TestCase):
    def test_network_denied_in_helper_and_children_inherited_fd_closed(self):
        program = r'''
import os, socket, subprocess, sys
from kid_agent.player.isolation import restrict_network
probe = socket.socket(socket.AF_INET)
fd = probe.detach()
restrict_network()
try:
    os.fstat(fd)
except OSError:
    pass
else:
    raise AssertionError('inherited socket survived')
for family in (socket.AF_INET, socket.AF_INET6, socket.AF_PACKET):
    try:
        socket.socket(family, socket.SOCK_DGRAM)
    except PermissionError:
        pass
    else:
        raise AssertionError(f'{family} socket was allowed')
with socket.socket(socket.AF_UNIX): pass
with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, socket.NETLINK_ROUTE): pass
subprocess.run([sys.executable, '-c', 'import socket\ntry: socket.socket(socket.AF_INET)\nexcept PermissionError: pass\nelse: raise AssertionError("descendant not restricted")'], check=True)
'''
        subprocess.run([sys.executable, '-c', program], check=True, timeout=7)
