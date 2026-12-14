import tempfile
import unittest
from pathlib import Path

from kid_agent.games.workspace import GameWorkspace


class WorkspaceTests(unittest.TestCase):
    def test_private_copy_is_the_tool_and_playtest_tree(self):
        base = {'index.html': b'<main>original</main>', 'icon.png': b'asset'}
        with tempfile.TemporaryDirectory() as temp:
            seen = []
            ws = GameWorkspace(base, playtest=seen.append)
            root = ws.start(Path(temp) / 'game')
            (root / 'index.html').write_text('<main>shell edit</main>')
            self.assertIn('shell edit', ws.call('read_file', {'path': 'index.html'})['text'])
            ws.call('replace_text', {'path': 'index.html', 'old_text': 'shell edit', 'new_text': 'tool edit'})
            self.assertEqual((root / 'index.html').read_bytes(), b'<main>tool edit</main>')
            ws.call('write_file', {'path': 'code/main.js', 'text': '// test'})
            ws.call('open_playtest', {})
            ws.call('submit_preview', {})
            (root / 'code/main.js').unlink()
            self.assertEqual(ws.candidate.files, seen[0])
            self.assertEqual(ws.candidate.files['code/main.js'], b'// test')
            self.assertEqual(base['index.html'], b'<main>original</main>')

    def test_revision_reopens_only_frozen_files_and_protects_credits(self):
        files = {'index.html': b'<main>v1</main>', 'import-credits.json': b'{}', 'art.png': b'art'}
        with tempfile.TemporaryDirectory() as temp:
            first = GameWorkspace(files)
            old = first.start(Path(temp) / 'old')
            first.call('write_file', {'path': 'index.html', 'text': '<main>blue</main>'})
            first.call('submit_preview', {})
            (old / 'index.html').write_text('late edit')
            second = GameWorkspace(first.candidate.files)
            root = second.start(Path(temp) / 'new')
            self.assertEqual(second.inspect()['index.html'], b'<main>blue</main>')
            with self.assertRaises(ValueError):
                second.call('delete_file', {'path': 'import-credits.json'})
            second.call('replace_text', {'path': 'index.html', 'old_text': 'blue', 'new_text': 'blue frog'})
            second.call('submit_preview', {})
            self.assertEqual(second.candidate.files, files | {'index.html': b'<main>blue frog</main>'})
            self.assertEqual(first.candidate.files['index.html'], b'<main>blue</main>')
            self.assertNotEqual(root, old)

    def test_planner_allowance_is_per_turn_and_reconnect_gets_a_fresh_copy(self):
        base = {'index.html': b'<main>original</main>'}
        args = {'path': 'index.html'}
        with tempfile.TemporaryDirectory() as temp:
            ws = GameWorkspace(base)
            root = ws.start(Path(temp) / 'planner')
            first = ws.reader()
            for _ in range(72):
                self.assertIn('original', first('read_file', args)['text'])
            with self.assertRaisesRegex(ValueError, 'tool limit'):
                first('read_file', args)
            (root / 'index.html').write_text('<main>planner experiment</main>')
            second = ws.reader()
            self.assertEqual(second('list_files', {}), ['index.html'])
            for _ in range(71):
                self.assertIn('planner experiment', second('read_file', args)['text'])
            with self.assertRaisesRegex(ValueError, 'tool limit'):
                second('list_files', {})
            for name in ('reconnected planner', 'builder'):
                fresh = GameWorkspace(base)
                fresh.start(Path(temp) / name)
                self.assertIn('original', fresh.reader()('read_file', args)['text'])
            for _ in range(72):
                fresh.call('list_files', {})
            with self.assertRaisesRegex(ValueError, 'tool limit'):
                fresh.call('list_files', {})

    def test_reject_external_protected_edits_and_links(self):
        for name in ('import-credits.json', 'icon.png'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                ws = GameWorkspace({'index.html': b'<main>ok</main>', name: b'original'})
                root = ws.start(Path(temp) / 'game')
                (root / name).write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    ws.call('submit_preview', {})
                (root / name).write_bytes(b'original')
                (root / 'other.js').symlink_to(root / 'index.html')
                with self.assertRaises((ValueError, OSError)):
                    ws.call('list_files', {})
                self.assertFalse(ws.submitted)
