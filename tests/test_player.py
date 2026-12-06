import subprocess
import sys
import unittest


class PresentationTests(unittest.TestCase):
    def test_existing_import_and_opt_in(self):
        from kid_agent.player.presentation import pixel_art
        credits = {'import-credits.json': b'{"source":"https://github.com/js13kGames/blind-fear"}'}
        self.assertTrue(pixel_art(credits))
        self.assertTrue(pixel_art({'kidagent-display.json': b'{"profile": "pixel-art"}\n'}))
        for raw in (b'[]', b'bad json', b'{"profile":"other"}', b'{"profile":"pixel-art", "width":99999}'):
            self.assertFalse(pixel_art({**credits, 'kidagent-display.json': raw}))
        for files in ({}, {'index.html': b'<title>Blind Fear</title>'}, {'import-credits.json': b'{}'}):
            self.assertFalse(pixel_art(files))

    def test_stage_centers_and_fits(self):
        from kid_agent.player.presentation import fit
        self.assertEqual(fit(1600, 900), (1.5, 200, 0))
        self.assertEqual(fit(400, 400), (.5, 0, 50))


class IsolationTests(unittest.TestCase):
    def test_presentation_workaround_is_child_only(self):
        import os
        from unittest.mock import patch
        from kid_agent.player.launch import player_environment
        with patch.dict(os.environ, {'WEBKIT_DISABLE_DMABUF_RENDERER': '0', 'WEBKIT_DISABLE_COMPOSITING_MODE': '1'}):
            child = player_environment()
            self.assertEqual(child['WEBKIT_DISABLE_DMABUF_RENDERER'], '1')
            self.assertNotIn('WEBKIT_DISABLE_COMPOSITING_MODE', child)
            self.assertEqual(os.environ['WEBKIT_DISABLE_DMABUF_RENDERER'], '0')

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
