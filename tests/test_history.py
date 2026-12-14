from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kid_agent.games import catalog, history
from kid_agent.games.catalog import Approval, GameCatalog, NothingChanged, StaleBase
from kid_agent.games.files import Candidate, FileBroker, materialize, snapshot, suggested_note
from kid_agent.games.metadata import commit_message
from kid_agent.paths import MANIFEST_LIMIT, encode
from tests.test_core import GAME, PLAN

FIRST = {**GAME, 'assets/cover.png': b'\x89PNG\0\xfe\xff'}
SECOND = {**FIRST, 'index.html': b'<html><body>A blue frog</body></html>'}
THIRD = {**FIRST, 'index.html': b'<html><body>A red frog</body></html>'}
NOTE = '  Blue frog! <not markup> & 🐸  '


class Crash(BaseException):
    pass


class GitHistory(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.catalog = GameCatalog(Path(temporary.name) / 'projects')
        self.draft = self.catalog.create(PLAN.title)
        self.root = self.catalog.directory(self.draft.id)
        self.repo = self.root / history.REPO
        self.manifest = self.root / 'project.json'
        self.journal = self.root / history.JOURNAL

    def approval(self, game, request=PLAN):
        return Approval.bind(game, snapshot(game.files), 'fixture/builder', request)

    def keep(self, game, files, message=None):
        return self.catalog.keep(self.approval(game), files, message=message)

    def git(self, *args):
        return subprocess.check_output([history.executable(), '--git-dir=' + str(self.repo), *args],
                                       cwd=self.root, env=history.ENV, timeout=5)

    def versions(self, game):
        return self.catalog.versions(game.id, game.revision)

    def restore(self, game, number):
        return self.catalog.restore(game.id, game.revision, number, receipt=self.versions(game).receipt)

    def test_real_git_and_literal_review_note(self):
        before = self.manifest.read_bytes()
        approval = self.approval(self.draft)
        worker = FileBroker(FIRST, playtest=lambda files: 'Opened the temporary test')
        worker.call('open_playtest', {})
        worker.call('submit_preview', {'commit_note': 'Added a frog'})
        self.assertFalse(self.repo.exists())
        self.assertEqual(self.manifest.read_bytes(), before)
        save = self.catalog.save_first(approval, worker.candidate)
        first = save.game
        self.assertFalse(save.history_pending)
        self.assertEqual(self.catalog.save_first(approval, worker.candidate), save)
        self.assertNotIn('playtest', self.catalog.read(first.id)[1]['revisions'][first.revision])
        self.assertEqual(self.git('rev-parse', 'main'), self.git('rev-parse', 'v1'))
        self.assertEqual(self.git('rev-list', '--count', 'main'), b'1\n')
        second = self.keep(first, SECOND, NOTE)
        self.assertEqual(self.catalog.read(second.id)[1]['revisions'][second.revision]['playtest'], 'manual')
        restored, source = self.restore(second, 1)
        self.assertNotEqual(restored.revision, first.revision)
        self.assertEqual(snapshot(restored.files), source)
        self.assertEqual(source, FIRST)
        self.assertEqual(snapshot(second.files), SECOND)
        self.assertEqual(self.git('rev-parse', 'v1^{tree}'), self.git('rev-parse', 'v3^{tree}'))
        self.assertEqual(self.git('ls-tree', '-r', 'v1'), self.git('ls-tree', '-r', 'v3'))
        self.assertEqual(self.git('show', 'v1:game/assets/cover.png'), FIRST['assets/cover.png'])
        self.assertEqual(self.git('show', 'v1:card.json'), encode({field: getattr(first, field) for field in ('title', 'goal', 'controls')}))
        self.assertEqual(self.git('rev-parse', 'v3^'), self.git('rev-parse', 'v2'))
        self.assertEqual(self.git('rev-parse', 'main'), self.git('rev-parse', 'v3'))
        self.assertEqual(self.git('tag', '--list'), b'v1\nv2\nv3\n')
        self.assertIn(NOTE.encode() + b'\n\nKid-Agent-Revision: ' + second.revision.encode(), self.git('cat-file', 'commit', 'v2'))
        log = self.git('log', '--all', '--oneline', '--decorate')
        for message in ('First playable version', 'Blue frog!', 'Brought back version 1'):
            self.assertIn(message.encode(), log)
        self.assertEqual(self.git('fsck', '--strict'), b'')
        entries = self.versions(restored).entries
        self.assertEqual([(v.number, v.message, v.current) for v in entries],
                         [(3, 'Brought back version 1', True), (2, NOTE, False), (1, 'First playable version', False)])
        self.assertEqual(self.catalog.base(self.approval(restored)), FIRST)
        fourth, _ = self.restore(restored, 2)
        self.assertEqual(self.git('rev-parse', 'v4^{tree}'), self.git('rev-parse', 'v2^{tree}'))
        self.assertEqual(self.git('rev-parse', 'main'), self.git('rev-parse', 'v4'))
        self.assertEqual(snapshot(fourth.files), SECOND)
        self.assertEqual(self.git('show', '-s', '--format=%an <%ae>', 'v1'), b'Kid Agent <kid-agent@localhost>\n')
        self.assertEqual(self.git('fsck', '--strict'), b'')

    def test_two_preview_changes_make_only_one_version(self):
        saved = self.keep(self.draft, FIRST)
        approval = self.approval(saved, catalog.DirectChange('Make it blue'))
        candidate = Candidate(SECOND, {'title': 'Jump'})
        for instruction, proposal in [('Try a red frog', {'controls': 'Press W'}),
                                      ('Restore the title', {'title': saved.title})]:
            request = catalog.PreviewChange.follow(approval, candidate, instruction)
            approval = self.approval(saved, request)
            self.assertEqual(self.catalog.base(approval), FIRST)
            worker = FileBroker(THIRD, card=request.preview_card)
            worker.call('submit_preview', proposal)
            candidate = request.result(worker.candidate, approval.base_card)
            self.assertEqual(self.git('tag', '--list'), b'v1\n')
        final = self.catalog.keep(approval, candidate.files, message=NOTE, proposed=candidate.card_changes)
        self.assertEqual(snapshot(saved.files), FIRST)
        self.assertEqual(snapshot(final.files), THIRD)
        self.assertEqual((final.title, final.controls), (saved.title, 'Press W'))
        self.assertEqual(self.git('tag', '--list'), b'v1\nv2\n')
        self.assertEqual(self.versions(final).entries[0].message, NOTE)
        self.assertIn(approval.digest, self.manifest.read_text())
        self.assertNotIn('Restore the title', self.manifest.read_text())

    def test_followup_of_saved_import_keeps_original_credits(self):
        from tests.test_import import build, Fixture, CARD, REPORT
        from kid_agent.games.files import IMPORT_CREDITS
        from uuid import uuid4

        job = build(Fixture())
        job.call('open_playtest', {})
        job.call('submit_preview', CARD | REPORT)
        saved = self.catalog.save_import(uuid4().hex, self.catalog.import_destination(), job.preview,
                                         model='test/builder', thinking='medium').game
        first = snapshot(saved.files)
        prior = self.approval(saved, catalog.DirectChange('Double the score'))
        worker = FileBroker(first, card=prior.card)
        worker.call('replace_text', dict(path='garden.js', old_text='score++', new_text='score += 2'))
        worker.call('submit_preview', {})
        request = catalog.PreviewChange.follow(prior, worker.candidate, 'Also change the goal')
        approval = self.approval(saved, request)
        updated = FileBroker(worker.candidate.files, card=request.preview_card)
        updated.call('submit_preview', {'goal': 'Reach thirty points'})
        candidate = request.result(updated.candidate, approval.base_card)
        final = self.catalog.keep(approval, candidate.files, proposed=candidate.card_changes, message='Doubled the score')
        self.assertEqual(snapshot(final.files)[IMPORT_CREDITS], first[IMPORT_CREDITS])
        self.assertIn(b'score += 2', snapshot(final.files)['garden.js'])
        self.assertEqual(snapshot(saved.files), first)
        self.assertEqual([v.number for v in self.versions(final).entries], [2, 1])

    def test_first_save_rejects_cover_only_and_stale_base(self):
        approval = self.approval(self.draft)
        blank = Candidate(catalog.BLANK | {'assets/cover.png': FIRST['assets/cover.png']}, {})
        with self.assertRaisesRegex(NothingChanged, 'blank game'):
            self.catalog.save_first(approval, blank)
        self.assertFalse(self.catalog.read(self.draft.id)[0].kept)
        path = self.draft.files / 'game.js'
        path.write_bytes(b'// Files edit before save')
        with self.assertRaises(StaleBase):
            self.catalog.save_first(approval, Candidate(FIRST, {}))
        self.assertFalse(self.repo.exists())
        fresh = self.approval(self.draft)
        result = self.catalog.save_first(fresh, Candidate(FIRST, {}))
        with self.assertRaises(StaleBase):
            self.catalog.save_first(fresh, Candidate(SECOND, {}))
        with self.assertRaises(StaleBase):
            self.catalog.save_first(self.approval(result.game), Candidate(SECOND, {}))
        self.assertEqual(self.git('tag', '--list'), b'v1\n')

    def test_first_save_disk_retry_and_history_pending(self):
        approval = self.approval(self.draft)
        candidate = Candidate(FIRST, {})
        with patch.object(history.Repository, 'commit', side_effect=history.HistoryError('fixture Git failure')):
            with self.assertRaisesRegex(history.HistoryError, 'fixture Git failure'):
                self.catalog.save_first(approval, candidate)
        self.assertFalse(self.catalog.read(self.draft.id)[0].kept)
        with patch.object(history, 'recover', side_effect=self.fail_after_manifest):
            saved = self.catalog.save_first(approval, candidate)
        self.assertTrue(saved.history_pending)
        self.assertEqual(snapshot(saved.game.files), FIRST)
        self.assertTrue(self.journal.exists())
        completed = self.catalog.save_first(approval, candidate)
        self.assertEqual(saved.game, completed.game)
        self.assertFalse(completed.history_pending)
        self.assertEqual(self.git('tag', '--list'), b'v1\n')
        self.assertEqual(self.git('fsck', '--strict'), b'')

    @staticmethod
    def fail_after_manifest(root, manifest, **_kw):
        if manifest['revisions'][manifest['current']]['kept']:
            raise OSError('fixture ref update unavailable')

    def test_shared_versions_wait_for_objects_and_never_recover_a_synced_journal(self):
        a_path, b_path = self.catalog.root.with_name('Home games'), self.catalog.root.with_name('Other games')
        a_path.mkdir(mode=0o700)
        a = GameCatalog.inspect(a_path).open()
        draft = a.create(PLAN.title)
        first = a.keep(self.approval(draft), FIRST)
        stale = self.approval(first)
        second = a.keep(stale, SECOND, message='Changed on A')
        shutil.copytree(a_path, b_path)
        # A sync client can reproduce the bytes without preserving Unix modes.
        for item in b_path.rglob('*'):
            item.chmod(0o775 if item.is_dir() else 0o664)
        b = GameCatalog.inspect(b_path).open()
        game, = b.scan()[0]
        with b.access(game.id, game.revision) as playable:
            self.assertEqual(snapshot(playable.files), SECOND)
        self.assertEqual(game.files.stat().st_mode & 0o777, 0o775)
        self.assertEqual(snapshot(game.files), SECOND)
        with self.assertRaises(StaleBase):
            b.keep(self.approval(second), THIRD, message='Approval from A')
        with self.assertRaises(StaleBase):
            b.restore(game.id, game.revision, 1, receipt=a.versions(second.id, second.revision).receipt)
        source = b_path / game.id / history.REPO
        repo = history.Repository(source, shared=True)
        commit = repo.read_commit(repo.refs()[history.MAIN])
        missing = source / 'objects' / commit.tree[:2] / commit.tree[2:]
        raw = missing.read_bytes()
        missing.unlink()
        self.assertEqual(b.scan()[0], [game])  # Offline Play is independent of Git.
        with self.assertRaisesRegex(history.HistoryError, 'Wait for Dropbox'):
            b.versions(game.id, game.revision)
        self.assertFalse(missing.exists())
        missing.write_bytes(raw)
        self.assertEqual([entry.number for entry in b.versions(game.id, game.revision).entries], [2, 1])
        project = source.parent
        pending = project / history.JOURNAL
        pending.write_bytes(b'{"schema":1}')
        before = {p.relative_to(project): p.read_bytes() for p in project.rglob('*') if p.is_file()}
        with patch.object(history, 'recover', side_effect=AssertionError('synced journal recovery')):
            self.assertEqual(b.scan()[0], [game])
            with self.assertRaisesRegex(history.HistoryError, 'pending transaction'):
                b.versions(game.id, game.revision)
        self.assertEqual(before, {p.relative_to(project): p.read_bytes() for p in project.rglob('*') if p.is_file()})
        pending.unlink()
        ref = source / 'refs/tags/v2'
        duplicate = ref.with_name('v2 (conflicted copy)')
        shutil.copy2(ref, duplicate)
        with self.assertRaisesRegex(history.HistoryError, 'conflicted'):
            b.keep(self.approval(game), THIRD, message='Not until conflict resolved')
        self.assertTrue(duplicate.exists())
        duplicate.unlink()
        third = b.keep(self.approval(game), THIRD, message='Turn taken on B')
        shutil.rmtree(a_path / game.id)
        shutil.copytree(project, a_path / game.id)
        refreshed, = a.scan()[0]
        self.assertEqual(refreshed.revision, third.revision)
        self.assertEqual(snapshot(refreshed.files), THIRD)
        self.assertEqual([v.message for v in a.versions(game.id, third.revision).entries][:2], ['Turn taken on B', 'Changed on A'])

    def test_nothing_changed_stale_review_and_files_can_be_kept_but_never_overwritten(self):
        first = self.keep(self.draft, FIRST)
        second = self.keep(first, SECOND, 'Changed the frog')
        with self.assertRaises(NothingChanged):
            self.keep(second, SECOND, 'No change')
        with self.assertRaises(NothingChanged):
            self.restore(second, 2)
        view = self.versions(second)
        approved = self.approval(second)
        index = second.files / 'index.html'
        index.write_bytes(THIRD['index.html'])
        with self.assertRaises(StaleBase):
            self.catalog.restore(second.id, second.revision, 1, receipt=view.receipt)
        with self.assertRaisesRegex(ValueError, 'uncommitted edits'):
            self.restore(second, 1)
        with self.assertRaises(StaleBase):
            self.catalog.keep(approved, FIRST, message='My note')
        self.assertEqual(index.read_bytes(), THIRD['index.html'])
        third = self.keep(second, THIRD, 'Kept my changes from Files')
        self.assertEqual(snapshot(third.files), THIRD)
        with self.assertRaises(StaleBase):
            self.catalog.restore(second.id, second.revision, 1, receipt=view.receipt)
        self.assertEqual(self.git('tag', '--list'), b'v1\nv2\nv3\n')
        view = self.versions(third)
        _, data = self.catalog.read(third.id)
        data['revisions'][third.revision]['controls'] = 'Now press W'
        self.manifest.write_bytes(encode(data))
        with self.assertRaises(StaleBase):
            self.catalog.restore(third.id, third.revision, 1, receipt=view.receipt)
        with self.assertRaisesRegex(ValueError, 'uncommitted edits'):
            self.restore(third, 1)

    def test_crash_before_manifest_drops_only_unpublished_candidate_then_retries(self):
        first = self.keep(self.draft, FIRST)
        original = self.manifest.read_bytes()
        oldtip = self.git('rev-parse', 'main')
        with patch.object(catalog, 'atomic', side_effect=Crash):
            with self.assertRaises(Crash):
                self.keep(first, SECOND, 'Blue frog')
        self.assertEqual(self.git('rev-parse', history.PENDING), (self.repo / history.PENDING).read_bytes())
        self.assertEqual(self.manifest.read_bytes(), original)
        self.assertTrue(self.journal.is_file())
        self.assertEqual(len(list(first.files.parent.iterdir())), 3)
        # Simulate Git being interrupted during pinning, leaving an expected verification lock.
        (self.repo / (history.MAIN + '.lock')).write_bytes(b'')
        self.catalog = GameCatalog(self.catalog.root)
        self.assertEqual(len(self.versions(first).entries), 1)
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.git('rev-parse', 'main'), oldtip)
        self.assertEqual(len(list(first.files.parent.iterdir())), 2)
        second = self.keep(first, SECOND, 'Blue frog')
        self.assertEqual(self.versions(second).entries[0].number, 2)

    def test_late_revision_collision_leaves_current_and_history_intact(self):
        first = self.keep(self.draft, FIRST)
        original = self.manifest.read_bytes()
        old_tip = self.git('rev-parse', 'main')
        real = catalog.rename_path_new
        for contents in (None, SECOND):
            occupant = {}

            def collide(source, dest):
                if contents is None:
                    dest.mkdir(mode=0o700)
                else:
                    materialize(dest, contents)  # Even identical bytes do not prove ownership.
                occupant.update(path=dest, inode=dest.stat().st_ino)
                try:
                    real(source, dest)
                finally:
                    if contents is not None:
                        source.parent.rename(self.root / 'moved staging')
                        source.parent.mkdir(mode=0o700)
                        (source.parent / 'unrelated').write_text('keep this')
                        occupant['scratch'] = source.parent

            with patch.object(catalog, 'rename_path_new', side_effect=collide), self.assertRaises(FileExistsError):
                self.keep(first, SECOND, 'Still blue')
            self.assertEqual(occupant['path'].stat().st_ino, occupant['inode'])
            if 'scratch' in occupant:
                self.assertEqual((occupant['scratch'] / 'unrelated').read_text(), 'keep this')
            self.assertEqual(self.manifest.read_bytes(), original)
            self.assertEqual(snapshot(self.catalog.read(first.id)[0].files), FIRST)
            self.assertEqual(self.git('rev-parse', 'main'), old_tip)
            self.assertEqual(self.git('tag', '--list'), b'v1\n')
            self.assertFalse(self.journal.exists())
            self.git('fsck', '--strict')

    def test_staged_history_publication_collisions_do_not_select_a_revision(self):
        original = self.manifest.read_bytes()
        real = catalog.rename_path_new
        for kind in ('stage', 'final'):
            occupant = {}

            def collide(source, dest):
                if (kind == 'stage' and dest.name.startswith('.history-')) or dest == self.repo:
                    dest.mkdir(mode=0o700)
                    occupant.update(path=dest, inode=dest.stat().st_ino)
                real(source, dest)

            with self.subTest(kind=kind), patch.object(catalog, 'rename_path_new', side_effect=collide):
                with self.assertRaises(FileExistsError):
                    self.keep(self.draft, FIRST)
            self.assertEqual(occupant['path'].stat().st_ino, occupant['inode'])
            self.assertEqual(list(occupant['path'].iterdir()), [])
            self.assertEqual(self.manifest.read_bytes(), original)
            self.assertEqual(list(self.draft.files.parent.iterdir()), [self.draft.files])
            self.assertFalse(self.journal.exists())
            occupant['path'].rmdir()
            self.assertFalse(list(self.root.glob('.history-*')))
        self.keep(self.draft, FIRST)
        self.assertEqual(self.git('fsck', '--strict'), b'')

    def test_first_save_restart_from_staged_repo_on_both_sides_of_publication(self):
        with patch.object(history, 'pin', side_effect=Crash):
            with self.assertRaises(Crash):
                self.keep(self.draft, FIRST)
        self.assertTrue(self.journal.exists())
        self.assertFalse(self.repo.exists())
        self.assertFalse(self.catalog.read(self.draft.id)[0].kept)
        self.assertEqual(list(self.draft.files.parent.iterdir()), [self.draft.files])
        atomic = catalog.atomic

        def published(path, data):
            atomic(path, data)
            raise Crash

        with patch.object(catalog, 'atomic', side_effect=published):
            with self.assertRaises(Crash):
                self.keep(self.draft, FIRST)
        first = self.catalog.read(self.draft.id)[0]
        self.assertTrue(first.kept)
        self.assertTrue(self.journal.exists())
        self.assertTrue(self.repo.exists())  # Publish the history directory before selecting the revision.
        stage = history.staging_path(self.root, first.revision)
        self.repo.rename(stage)  # Simulate a journal left by the older publication order.
        self.catalog = GameCatalog(self.catalog.root)
        with self.catalog.access(first.id, first.revision) as current:
            self.assertEqual(snapshot(current.files), FIRST)
        self.assertFalse(self.repo.exists())  # Play does not run Git.
        entries = self.versions(first).entries
        self.assertEqual([(v.number, v.message) for v in entries], [(1, 'First playable version')])
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.git('rev-parse', 'main'), self.git('rev-parse', 'v1'))
        self.assertEqual(self.git('fsck', '--strict'), b'')

    def test_restart_after_history_move_before_first_manifest(self):
        with patch.object(catalog, 'atomic', side_effect=Crash), self.assertRaises(Crash):
            self.keep(self.draft, FIRST)
        self.assertTrue(self.repo.is_dir())
        self.assertTrue(self.journal.is_file())
        self.assertEqual(self.catalog.read(self.draft.id)[0], self.draft)
        self.catalog = GameCatalog(self.catalog.root)
        first = self.keep(self.draft, FIRST)
        self.assertEqual(self.versions(first).entries[0].number, 1)
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.git('fsck', '--strict'), b'')

    def test_failure_after_manifest_replace_and_later_after_ref_advancement(self):
        def replaced(path, data):
            original(path, data)
            raise OSError('manifest directory sync failed after replace')

        original = catalog.atomic
        with patch.object(catalog, 'atomic', side_effect=replaced):
            first = self.keep(self.draft, FIRST)
        self.assertEqual(self.versions(first).entries[0].number, 1)
        self.assertFalse(self.journal.exists())
        original_tx = history.Repository.transaction

        def advanced(repo, commands):
            original_tx(repo, commands)
            if any(command.startswith(f'update {history.MAIN} ') for command in commands):
                raise OSError('power cut after refs')

        with patch.object(history.Repository, 'transaction', advanced):
            second = self.keep(first, SECOND, 'Blue frog')
        self.assertEqual(self.catalog.read(second.id)[0], second)
        self.assertTrue(self.journal.exists())
        self.assertEqual(self.git('rev-parse', 'main'), self.git('rev-parse', 'v2'))
        self.catalog = GameCatalog(self.catalog.root)
        self.assertEqual(len(self.versions(second).entries), 2)
        self.assertFalse(self.journal.exists())
        with self.assertRaises(StaleBase):
            self.keep(first, SECOND, 'Blue frog')

    def test_restart_after_manifest_with_partial_refs_never_moves_past_unexpected_ref(self):
        first = self.keep(self.draft, FIRST)
        original_tx = history.Repository.transaction

        def cut_before_advance(repo, commands):
            if any(command.startswith(f'update {history.MAIN} ') for command in commands):
                raise Crash
            original_tx(repo, commands)

        with patch.object(history.Repository, 'transaction', cut_before_advance):
            with self.assertRaises(Crash):
                self.keep(first, SECOND, 'Blue frog')
        second = self.catalog.read(first.id)[0]
        self.assertEqual(snapshot(second.files), SECOND)
        tag = self.repo / 'refs/tags/v2'
        candidate = (self.repo / history.PENDING).read_bytes()
        tag.write_bytes(self.git('rev-parse', 'v1'))
        with self.assertRaisesRegex(history.HistoryError, 'damaged'):
            self.versions(second)
        self.assertTrue(self.journal.exists())
        self.assertEqual(tag.read_bytes(), self.git('rev-parse', 'v1'))
        # A crash during the ref transaction can leave just the matching tag and an expected lock.
        tag.write_bytes(candidate)
        (self.repo / (history.MAIN + '.lock')).write_bytes(candidate)
        self.assertEqual(self.versions(second).entries[0].message, 'Blue frog')
        self.assertEqual(self.git('rev-parse', 'main'), candidate)
        self.assertFalse(self.journal.exists())
        self.assertFalse((self.repo / history.PENDING).exists())

    def test_missing_git_unknown_repo_layout_and_linked_objects_leave_play_intact(self):
        real_run = history._run
        seen = []

        def record(argv, **opts):
            seen.append(argv)
            return real_run(argv, **opts)

        with patch.dict('os.environ', {'GIT_CONFIG_COUNT': '1', 'GIT_CONFIG_KEY_0': 'user.name',
                                       'GIT_CONFIG_VALUE_0': 'Not Kid Agent', 'GIT_DIR': '/wrong', 'GIT_INDEX_FILE': '/invalid'}):
            with patch.object(history, '_run', side_effect=record):
                first = self.keep(self.draft, FIRST)
        self.assertTrue(all(isinstance(call, list) and call[2].startswith('--git-dir=') for call in seen))
        moved = self.root / 'history-copy'

        def playable():
            with self.catalog.access(first.id, first.revision) as game:
                self.assertEqual(snapshot(game.files), FIRST)

        with patch.object(history.shutil, 'which', return_value=None):
            playable()
            with self.assertRaisesRegex(history.HistoryError, 'not installed'):
                self.versions(first)
        self.repo.rename(moved)
        for linked in (False, True):
            if linked:
                self.repo.symlink_to(moved, target_is_directory=True)
            playable()
            with self.assertRaises((OSError, ValueError)):
                self.keep(first, SECOND, 'No silent repair')
            self.assertEqual(self.catalog.read(first.id)[0], first)
        self.repo.unlink()
        moved.rename(self.repo)
        item = next((self.repo / 'objects').glob('*/*'))
        original = self.root / 'object-copy'
        item.rename(original)
        item.symlink_to(original)
        playable()
        with self.assertRaises(history.HistoryError):
            self.versions(first)
        item.unlink()
        original.rename(item)
        path = self.repo / 'config'
        path.write_bytes(path.read_bytes() + b'[include]\npath = /tmp/unknown\n')
        with self.assertRaises(history.HistoryError):
            self.versions(first)

    def test_full_manifest_before_any_git_write(self):
        _, data = self.catalog.read(self.draft.id)
        data['padding'] = ''
        data['padding'] = '0' * (MANIFEST_LIMIT - len(encode(data)))
        original = encode(data)
        self.manifest.write_bytes(original)
        with self.assertRaisesRegex(ValueError, 'size limit'):
            self.keep(self.draft, FIRST)
        self.assertFalse(self.repo.exists())
        self.assertFalse(self.journal.exists())
        self.assertEqual(self.manifest.read_bytes(), original)
        self.assertEqual(list(self.draft.files.parent.iterdir()), [self.draft.files])

    def test_branched_legacy_import_on_restore_retains_off_line_tags_and_draft(self):
        _, m = self.catalog.read(self.draft.id)
        old = ('1' * 32, '2' * 32, '3' * 32)
        for rev, source in zip(old, (FIRST, SECOND, THIRD)):
            materialize(self.draft.files.parent / rev, source)
            m['revisions'][rev] = {'title': PLAN.title, 'controls': PLAN.controls, 'goal': PLAN.goal,
                                  'kept': True, 'parent': self.draft.revision if rev == old[0] else old[0]}
        m['current'] = old[1]
        self.manifest.write_bytes(encode(m))
        earlier = self.catalog.read(self.draft.id)[0]
        view = self.versions(earlier)
        self.assertEqual([(v.revision, v.message, v.current) for v in view.entries],
                         [(old[2], 'Earlier save', False), (old[1], 'Earlier save', True), (old[0], 'Earlier save', False)])
        self.assertFalse(self.repo.exists())
        self.assertEqual(self.manifest.read_bytes(), encode(m))
        with self.assertRaises(NothingChanged):
            self.keep(earlier, SECOND, 'No change')
        with self.assertRaises(NothingChanged):
            self.restore(earlier, 2)
        self.assertFalse(self.repo.exists())
        # An invalid retained game cannot overwrite the original library during import.
        broken = earlier.files.with_name(old[0]) / 'index.html'
        broken.write_bytes(b'bad html')
        with self.assertRaises(ValueError):
            self.catalog.restore(earlier.id, earlier.revision, 3, receipt=view.receipt)
        self.assertFalse(self.repo.exists())
        self.assertEqual(snapshot(earlier.files), SECOND)
        self.assertEqual(self.manifest.read_bytes(), encode(m))
        self.assertEqual(broken.read_bytes(), b'bad html')
        broken.write_bytes(FIRST['index.html'])
        brought, files = self.catalog.restore(earlier.id, earlier.revision, 3, receipt=view.receipt)
        self.assertEqual(files, THIRD)
        self.assertEqual(self.git('rev-parse', 'v4^'), self.git('rev-parse', 'v2'))
        self.assertEqual(self.git('rev-parse', 'v3^'), self.git('rev-parse', 'v1'))
        self.assertEqual(self.git('rev-parse', 'v2^'), self.git('rev-parse', 'v1'))
        self.assertEqual(self.git('rev-parse', 'v4^{tree}'), self.git('rev-parse', 'v3^{tree}'))
        self.assertEqual(self.git('show', '-s', '--format=%at', 'v1'), b'0\n')
        self.assertEqual(self.git('fsck', '--strict'), b'')
        self.assertTrue(self.draft.files.is_dir())
        self.assertEqual(len(self.versions(brought).entries), 4)

    def test_restore_rejects_non_game_tree_modes_paths_and_card(self):
        first = self.keep(self.draft, FIRST)
        repo = history.Repository(self.repo)
        original = repo.read_commit(self.git('rev-parse', 'v1').decode().strip())
        card = self.git('rev-parse', 'v1:card.json').decode().strip()
        blob = repo._blob(b'<html><body></body></html>')
        for line in (f'120000 blob {blob}\tindex.html', f'100755 blob {blob}\tindex.html',
                     f'100644 blob {blob}\t.git', f'100644 blob {blob}\tlicense.json'):
            with self.subTest(line=line):
                tree = repo._written_oid(repo.run('mktree', '-z', data=(line + '\0').encode('ascii')))
                root = repo._written_oid(repo.run('mktree', '-z', data=(
                    f'040000 tree {tree}\tgame\0' f'100644 blob {card}\tcard.json\0').encode('ascii')))
                with self.assertRaises(ValueError):
                    repo.contents(history.Commit(original.oid, original.parent, root, first.revision, original.message))
        wrong = repo.tree(FIRST, {'title': 'A', 'goal': 'B', 'controls': 'C'})
        wrong_card = repo._blob(b'{"title":"No goal or controls"}\n')
        game_tree = self.git('rev-parse', 'v1:game').decode().strip()
        root = repo._written_oid(repo.run('mktree', '-z', data=(
            f'040000 tree {game_tree}\tgame\0' f'100644 blob {wrong_card}\tcard.json\0').encode('ascii')))
        self.assertNotEqual(wrong, root)
        with self.assertRaises(history.HistoryError):
            repo.contents(history.Commit(original.oid, original.parent, root, first.revision, original.message))


class Notes(unittest.TestCase):
    def test_broker_screens_proposals_and_freezes_note_separately_from_card(self):
        for raw in ('Make apples blue', 'Made the frog green', 'Made a frog at my school', 'Added https://example.test',
                    'Added example.test to a sign', 'Added _green_ apples', 'Added <b>apples</b>', 'Added a\nred frog',
                    'Added a\u2028blue frog', 'Added a frog\u2066', 'Added a frog using example@example.test',
                    'Added a frog at 6842 Oak Avenue', 'Added a drawing of Jane Doe', 'Added a frog' + '!' * 70, True):
            broker = FileBroker(FIRST, note_exclude=('The worker brief says: MADE THE FROG GREEN!',))
            broker.call('submit_preview', {'commit_note': raw})
            self.assertIsNone(broker.candidate.commit_note, raw)
            self.assertEqual(suggested_note(broker.candidate, FIRST), 'Updated the game')
        args = {'commit_note': 'Made the apples blue', 'controls': 'Press W.'}
        broker = FileBroker(FIRST, card={'controls': 'Press Space.'})
        broker.call('submit_preview', args)
        args['commit_note'] = 'After submit'
        self.assertEqual(broker.candidate.commit_note, 'Made the apples blue')
        self.assertEqual(dict(broker.candidate.card_changes), {'controls': 'Press W.'})
        self.assertEqual(commit_message(NOTE), NOTE)
        for invalid in (None, ' ', 'a' * 73, 'a\nb', 'a\u2029b', 'a\t', '\x7f'):
            with self.assertRaises(ValueError):
                commit_message(invalid)
