"""Owned projects, one-time seed recovery and guarded desktop Trash."""
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from kid_agent.__main__ import main
from kid_agent.games import catalog
from kid_agent.games.catalog import GameCatalog, SNAKE_ID, SNAKE_MARKER
from kid_agent.games.files import snapshot
from kid_agent.paths import RESOURCES, encode

BUNDLE = RESOURCES / 'starters' / 'snake'


class LibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.root = self.home / 'projects'
        self.games = GameCatalog(self.root)

    def test_check_is_read_only(self):
        env = {name: str(self.home / name) for name in
               ('XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_STATE_HOME')}
        with patch.dict(os.environ, env | {'HOME': str(self.home)}), redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(main(['--check']), 0)
        self.assertIn('Snake: files verified', printed.getvalue())
        self.assertEqual(list(self.home.iterdir()), [])

    def test_first_and_concurrent_loads_seed_exactly_one_owned_sample(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: GameCatalog(self.root).projects(kept_only=True), range(12)))
        games, errors = results[0]
        self.assertEqual(errors, [])
        self.assertTrue(all(result == (games, []) for result in results))
        game, = games
        self.assertEqual((game.id, game.title, game.kept), (SNAKE_ID, 'Snake', True))
        self.assertEqual(snapshot(game.files), snapshot(BUNDLE / 'files'))
        self.assertEqual((self.root / game.id / 'UPSTREAM.txt').read_bytes(), (BUNDLE / 'UPSTREAM.txt').read_bytes())
        self.assertEqual(self.games.read(game.id)[1]['provenance']['license'], 'CC0-1.0')

    def test_interrupted_before_and_after_publication_and_delete_before_marker(self):
        with patch.object(catalog, 'materialize', side_effect=OSError('copy interrupted')):
            self.assertEqual(self.games.projects()[0], [])
        self.assertFalse((self.root / SNAKE_ID).exists())
        self.assertFalse((self.root / SNAKE_MARKER).exists())
        with patch.object(GameCatalog, '_complete_seed', side_effect=OSError('marker interrupted')):
            published, errors = self.games.projects()
        self.assertTrue(errors)
        snake, = published
        self.assertFalse((self.root / SNAKE_MARKER).exists())
        self.assertEqual(GameCatalog(self.root).projects(), (published, []))
        (self.root / SNAKE_MARKER).unlink()  # Another interruption after publication.
        moved = self.home / 'trashed-snake'
        self.games.delete(snake.id, snake.revision, lambda path: path.rename(moved))
        self.assertEqual(GameCatalog(self.root).projects(), ([], []))
        self.assertTrue((self.root / SNAKE_MARKER).is_file())
        self.assertEqual(snapshot(moved / 'revisions' / snake.revision), snapshot(BUNDLE / 'files'))
        self.assertTrue((moved / 'UPSTREAM.txt').is_file())
        def open_deleted():
            with self.games.access(snake.id, snake.revision):
                self.fail('a deleted game opened')

        for action in (lambda: self.games.read(snake.id), lambda: self.games.directory(snake.id), open_deleted,
                       lambda: self.games.delete(snake.id, snake.revision, Mock())):
            with self.assertRaises(FileNotFoundError):
                action()
            self.assertFalse((self.root / snake.id).exists())

    def test_bad_sample_does_not_hide_existing_projects_or_overwrite_reserved_path(self):
        draft = self.games.create('My project')
        with patch.object(catalog, '_snake_sample', side_effect=ValueError('bad sample')):
            games, errors = self.games.projects()
        self.assertEqual(games, [draft])
        self.assertTrue(errors)
        occupied = self.root / SNAKE_ID
        occupied.mkdir(mode=0o700)
        (occupied / 'note').write_text('untouched')
        games, errors = self.games.projects()
        self.assertEqual(games, [draft])
        self.assertTrue(errors)
        self.assertEqual(list(occupied.iterdir()), [occupied / 'note'])
        self.assertEqual((occupied / 'note').read_text(), 'untouched')

    def test_legacy_drafts_and_kept_history_have_no_migration_writes(self):
        files = snapshot(BUNDLE / 'files')
        self.games._make_root()
        ids = ('a' * 32, 'b' * 32, 'c' * 32)
        for key, title, provenance, source in (
            (ids[0], 'Basic Snake Remix', catalog._legacy_provenance('snake'), files),
            (ids[1], 'Basic Pong Remix', catalog._legacy_provenance('pong'), catalog.BLANK),
            (ids[2], 'My Rocket Remix', {'blank': True}, catalog.BLANK),
        ):
            self.games._publish(key, {'title': title, 'goal': 'Go!', 'controls': 'Use arrows.', 'kept': False}, source, provenance)
        pong, old = self.games.read(ids[1])
        approval = catalog.Approval.bind(pong, snapshot(pong.files), 'test/builder',
                                         catalog.Plan('Pong on Mars Remix', 'Win!', 'Use arrows.', 'Score once.',
                                                      'Change the rules.', 'Use lower gravity for the bounce.'))
        new = self.games.keep(approval, catalog.BLANK)
        old_dirs = {key: {p.relative_to(self.root / key): p.read_bytes() for p in (self.root / key).rglob('*') if p.is_file()}
                    for key in ids}
        games, errors = self.games.projects()
        self.assertFalse(errors)
        self.assertEqual({g.id: g.title for g in games}, {ids[0]: 'Snake', ids[1]: 'Pong on Mars Remix',
                                                           ids[2]: 'My Rocket Remix', SNAKE_ID: 'Snake'})
        self.assertEqual(self.games.read(ids[0])[1]['revisions'][self.games.read(ids[0])[0].revision]['title'], 'Basic Snake Remix')
        self.assertEqual(self.games.read(ids[1])[1]['revisions'][new.revision]['parent'], old['current'])
        for key, entries in old_dirs.items():
            self.assertEqual(entries, {p.relative_to(self.root / key): p.read_bytes()
                                      for p in (self.root / key).rglob('*') if p.is_file()})
        (self.games.read(ids[0])[0].files / 'index.html').write_bytes(catalog.BLANK['index.html'])
        self.assertEqual(self.games.read(ids[0])[0].title, 'Basic Snake Remix')

    def test_library_does_not_create_directories_through_linked_parents(self):
        target = self.home / 'elsewhere'
        target.mkdir()
        link = self.home / 'linked'
        link.symlink_to(target, target_is_directory=True)
        catalog = GameCatalog(link / 'projects')
        self.assertEqual(catalog.projects()[0], [])
        with self.assertRaisesRegex(ValueError, 'linked path'):
            catalog.create()
        self.assertEqual(list(target.iterdir()), [])

    def test_invalid_ids_links_conflicts_and_trash_failure_leave_projects_intact(self):
        trash = Mock(side_effect=OSError('Trash unavailable'))
        draft = self.games.create('A game')
        root = self.games.directory(draft.id)
        link = self.root / ('b' * 32)
        link.symlink_to(root, target_is_directory=True)
        for key in ('../outside', link.name, 'c' * 32):
            with self.subTest(key=key), self.assertRaises((OSError, ValueError)):
                self.games.delete(key, draft.revision, trash)
        self.assertFalse((self.root / ('c' * 32)).exists())
        manifest = root / 'project.json'
        moved = root / 'real.json'
        manifest.rename(moved)
        manifest.symlink_to(moved)
        with self.assertRaises(OSError):
            self.games.delete(draft.id, draft.revision, trash)
        manifest.unlink()
        moved.rename(manifest)
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.games.delete(draft.id, 'a' * 32, trash)
        with self.games.access(draft.id):
            with self.assertRaises(BlockingIOError):
                self.games.delete(draft.id, draft.revision, trash)
        trash.assert_not_called()
        with self.assertRaisesRegex(OSError, 'Trash unavailable'):
            self.games.delete(draft.id, draft.revision, trash)
        trash.assert_called_once_with(root)
        self.assertEqual(self.games.read(draft.id)[0], draft)
        self.assertEqual(snapshot(draft.files), catalog.BLANK)
        draft.files.rename(draft.files.with_name('actual'))
        draft.files.symlink_to(draft.files.with_name('actual'), target_is_directory=True)
        with self.assertRaises(ValueError):
            with self.games.access(draft.id, draft.revision):
                self.fail('a linked revision opened')


if __name__ == '__main__':
    unittest.main()
