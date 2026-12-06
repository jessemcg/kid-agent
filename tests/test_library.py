"""Owned projects, one-time seed recovery and guarded desktop Trash."""
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from kid_agent import paths
from kid_agent.__main__ import main
from kid_agent.games import catalog
from kid_agent.games.catalog import GameCatalog, LibraryError, LIBRARY_MARKER, SNAKE_ID, SNAKE_MARKER, WAITING
from kid_agent.games.files import snapshot
from kid_agent.paths import RESOURCES, encode

BUNDLE = RESOURCES / 'starters' / 'snake'


class LibraryFixture:
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.root = self.home / 'projects'
        self.games = GameCatalog(self.root)


class LibraryTests(LibraryFixture, unittest.TestCase):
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

    def test_snake_publication_does_not_replace_a_late_empty_directory(self):
        real = catalog.rename_path_new
        occupied = self.root / SNAKE_ID
        inode = None

        def collide(source, dest):
            nonlocal inode
            self.assertEqual(dest, occupied)
            dest.mkdir(mode=0o700)
            inode = dest.stat().st_ino
            real(source, dest)

        with patch.object(catalog, 'rename_path_new', side_effect=collide):
            games, errors = self.games.projects()
        self.assertFalse(games)
        self.assertTrue(errors)
        self.assertEqual(occupied.stat().st_ino, inode)
        self.assertFalse(list(occupied.iterdir()))
        self.assertFalse(list(self.root.glob('.new-*')))
        self.assertFalse((self.root / SNAKE_MARKER).exists())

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


class SharedLibraryTests(LibraryFixture, unittest.TestCase):
    def make_replicas(self):
        left, right = self.home / 'Jesse games', self.home / 'Kelly games'
        left.mkdir(mode=0o700)
        choice = GameCatalog.inspect(left)
        self.assertEqual(choice.setup, 'new')
        self.assertEqual(list(left.iterdir()), [])
        a = choice.open()
        shutil.copytree(left, right)
        b = GameCatalog.inspect(right).open()
        self.assertEqual(a.identity, b.identity)
        return a, b

    def test_reject_project_and_resolved_descendants_without_writing(self):
        from kid_agent.games.catalog import Approval, Plan

        snake, = self.games.projects()[0]
        plan = Plan('Snake remix', 'Get points', 'Arrows', 'Reach an apple', 'New title', 'Keep the controls.')
        newer = self.games.keep(Approval.bind(snake, snapshot(snake.files), 'fixture/builder', plan),
                                snapshot(snake.files), message='Rename Snake')
        project = newer.files.parent.parent
        prefs = self.home / 'preferences.json'
        prefs.write_bytes(b'existing settings')
        link = self.home / 'linked revision'
        link.symlink_to(newer.files)
        before = {p: p.read_bytes() for p in project.rglob('*') if p.is_file()}
        (newer.files / LIBRARY_MARKER).write_bytes(encode({'schema': 1, 'id': 'b' * 32}))
        before[newer.files / LIBRARY_MARKER] = (newer.files / LIBRARY_MARKER).read_bytes()
        for folder in (project, newer.files.parent, newer.files, link, project / 'history.git' / 'objects'):
            with self.subTest(folder=folder), self.assertRaisesRegex(LibraryError, 'not a saved game'):
                GameCatalog.inspect(folder)
        self.assertEqual({p: p.read_bytes() for p in project.rglob('*') if p.is_file()}, before)
        self.assertEqual(prefs.read_bytes(), b'existing settings')

    def test_partial_delivery_and_initializer_recheck(self):
        self.root.mkdir()
        choice = GameCatalog.inspect(self.root)
        project = self.root / ('a' * 32)
        project.mkdir()
        for check in (lambda: GameCatalog.inspect(self.root), choice.open):
            with self.assertRaisesRegex(LibraryError, 'Waiting for sync'):
                check()
        self.assertEqual(list(self.root.iterdir()), [project])
        self.assertFalse(list(project.iterdir()))
        project.rmdir()
        (self.root / 'revisions').mkdir()
        (self.root / 'project.json').write_text('{}')
        with self.assertRaisesRegex(LibraryError, 'not a saved game'):
            choice.open()
        self.assertFalse((self.root / LIBRARY_MARKER).exists())

    def test_partial_legacy_without_library_identity_waits_for_sync(self):
        draft = self.games.create()
        self.games._complete_seed()
        raw = (self.root / SNAKE_MARKER).read_bytes()
        draft.files.parent.rename(self.home / 'delayed-revisions')
        with self.assertRaisesRegex(LibraryError, 'Waiting for sync'):
            GameCatalog.inspect(self.root)
        self.assertFalse((self.root / LIBRARY_MARKER).exists())
        self.assertEqual((self.root / SNAKE_MARKER).read_bytes(), raw)
        (self.home / 'delayed-revisions').rename(draft.files.parent)
        self.assertEqual(GameCatalog.inspect(self.root).setup, 'legacy')

    def test_initializer_never_replaces_a_late_identity(self):
        self.root.mkdir()
        choice = GameCatalog.inspect(self.root)
        marker = self.root / LIBRARY_MARKER
        raw = encode({'schema': 1, 'id': 'a' * 32})
        inode = None
        real = paths.rename_new

        def collide(*args):
            nonlocal inode
            marker.write_bytes(raw)
            inode = marker.stat().st_ino
            real(*args)

        with patch.object(paths, 'rename_new', side_effect=collide), self.assertRaises(FileExistsError):
            choice.open()
        self.assertEqual(marker.stat().st_ino, inode)
        self.assertEqual(marker.read_bytes(), raw)
        self.assertEqual(list(self.root.iterdir()), [marker])

    def test_shared_missing_replaced_and_read_only_are_never_initialized(self):
        a, b = self.make_replicas()
        self.assertEqual(a.scan(), ([], {}, {}))
        self.assertFalse((a.root / SNAKE_MARKER).exists())
        draft = a.create('Shared draft')
        a.root.chmod(0o500)
        for action in (a.scan, a.create, lambda: a.read(draft.id)):
            with self.assertRaisesRegex(LibraryError, 'Read, write and search'):
                action()
        a.root.chmod(0o700)
        a.root.rename(self.home / 'disconnected')
        for action in (a.scan, a.create):
            with self.assertRaisesRegex(LibraryError, str(a.root)):
                action()
        self.assertFalse(a.root.exists())
        a.root.mkdir(mode=0o700)
        with self.assertRaises(LibraryError):
            a.create()
        self.assertEqual(list(a.root.iterdir()), [])
        replacement = GameCatalog.inspect(a.root).open()
        with self.assertRaisesRegex(LibraryError, 'identity changed'):
            a.scan()
        self.assertEqual(replacement.scan(), ([], {}, {}))
        self.assertEqual(b.scan(), ([], {}, {}))

    def test_select_populated_shared_folder_through_link(self):
        root = self.home / 'Dropbox games'
        root.mkdir()
        root.chmod(0o775)
        unrelated = root / 'unrelated.txt'
        unrelated.write_text('keep me')
        link = self.home / 'linked'
        link.symlink_to(root)
        catalog = GameCatalog.inspect(link).open()
        self.assertEqual(catalog.root, root)
        game = catalog.create()
        reopened = GameCatalog.inspect(link).open()
        games, problems, _ = reopened.scan()
        self.assertEqual([g.id for g in games], [game.id])
        self.assertFalse(problems)
        self.assertEqual(unrelated.read_text(), 'keep me')
        self.assertEqual(root.stat().st_mode & 0o777, 0o775)

    def test_adopt_complete_legacy_without_rewriting_and_never_reseed_snake(self):
        snake, = self.games.projects()[0]
        self.games.delete(snake.id, snake.revision, lambda p: p.rename(self.home / 'trash'))
        draft = self.games.create()
        with self.games.access(draft.id):  # Include the existing project lock in the replica.
            pass
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        for item in self.root.rglob('*'):
            item.chmod(0o755 if item.is_dir() else 0o644)
        # Model a replica whose metadata names a different owner without
        # privileged chown or changing the test process's filesystem access.
        with patch.object(os, 'getuid', return_value=os.getuid() + 1):
            choice = GameCatalog.inspect(self.root)
            self.assertEqual(choice.setup, 'legacy')
            shared = choice.open()
            self.assertEqual([g.id for g in shared.scan()[0]], [draft.id])
            with shared.access(draft.id) as playable:
                self.assertEqual(snapshot(playable.files), catalog.BLANK)
        self.assertEqual(before, {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob('*')
                                  if p.is_file() and p.name != LIBRARY_MARKER})
        self.assertFalse((self.root / SNAKE_ID).exists())

    def test_staged_delivery_same_revision_asset_change_and_conflict(self):
        a, b = self.make_replicas()
        draft, sibling = a.create('Draft on A'), b.create('Healthy sibling')
        project = b.root / draft.id
        project.mkdir(mode=0o700)
        shutil.copy2(a.root / draft.id / 'project.json', project)
        games, problems, _ = b.scan()
        self.assertEqual(games, [sibling])
        self.assertIn(WAITING, problems[draft.id])
        self.assertFalse((project / '.lock').exists())
        with self.assertRaises(FileNotFoundError):
            with b.access(draft.id):
                self.fail('incomplete project opened')
        shutil.copytree(draft.files.parent, project / 'revisions')
        with patch.object(catalog, 'snapshot', wraps=catalog.snapshot) as read:
            games, problems, art = b.scan()
            self.assertEqual([g.id for g in games], [draft.id, sibling.id])
            self.assertFalse(problems)
            self.assertEqual(read.call_count, 1)
            b.scan()
            self.assertEqual(read.call_count, 1, 'unchanged revision bytes were reread')
            current = next(g for g in games if g.id == draft.id)
            (current.files / 'assets').mkdir(mode=0o700)
            (current.files / current.cover).write_bytes(b'late cover')
            _, _, next_art = b.scan()
            self.assertNotEqual(art[draft.id], next_art[draft.id])
        duplicate = project / 'project (conflicted copy).json'
        shutil.copy2(project / 'project.json', duplicate)
        games, problems, _ = b.scan()
        self.assertEqual(games, [sibling])
        self.assertIn('Conflicting', problems[draft.id])
        trash = Mock()
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            b.delete(draft.id, draft.revision, trash)
        trash.assert_not_called()
        self.assertTrue(duplicate.exists())


if __name__ == '__main__':
    unittest.main()
