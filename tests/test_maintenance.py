import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import mock_open, patch

from kid_agent import paths
from kid_agent.maintenance import cli, gui_update

SOURCE = Path(__file__).resolve().parents[1]


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='ka-maint-')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.src = self.root / 'repository'
        self.src.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        fake_uv = self.bin / 'uv'
        fake_uv.write_text('''#!/bin/sh
set -eu
if [ "$1" = --version ]; then echo 'uv 0.11.8'; exit; fi
[ "$1 $2" = 'sync --locked' ]
[ "${UV_PROJECT_ENVIRONMENT#*/runtimes/}" != "$UV_PROJECT_ENVIRONMENT" ]
mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"
ln -s /usr/bin/python3 "$UV_PROJECT_ENVIRONMENT/bin/python"
''')
        fake_uv.chmod(0o755)
        self.env = {'HOME': str(self.home), 'PATH':str(self.bin)+os.pathsep+os.environ['PATH'],
                    'XDG_STATE_HOME':str(self.root/'state'), 'XDG_CONFIG_HOME':str(self.root/'config'),
                    'XDG_DATA_HOME':str(self.root/'data'), 'XDG_CACHE_HOME':str(self.root/'cache')}
        self.addCleanup(patch.stopall)
        patch.dict(os.environ, self.env, clear=True).start()
        self.git('init', '-b', 'main')
        self.git('config','user.name','Fixture')
        self.git('config','user.email','fixture@example.invalid')
        for rel in ['scripts/dispatch.py', 'scripts/kid-agent.desktop', 'kid_agent/__init__.py', 'kid_agent/paths.py',
                    'kid_agent/maintenance/__init__.py','kid_agent/maintenance/cli.py'] + [
                    str(p.relative_to(SOURCE)) for p in (SOURCE / 'kid_agent/resources/icons').iterdir()]:
            target = self.src / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SOURCE/rel, target)
            if rel in ('scripts/dispatch.py', 'kid_agent/maintenance/cli.py'):
                target.write_text(target.read_text().replace(cli.ORIGIN, str(self.src)))
        self.version('release one', 'initial lock')
        self.first = self.commit('initial')
        self.install = cli.Install(origin=str(self.src))
        self.sensitive = {
            self.root/'config/kid-agent/settings.json': b'private parent settings',
            self.root/'data/kid-agent/projects/project/source.js': b'child game',
            self.root/'data/kid-agent/projects/project/variant.png': b'child art',
        }
        for p, raw in self.sensitive.items():
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(raw)

    def git(self, *args):
        return subprocess.run(['git','-C',str(self.src),*args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode().strip()

    def version(self, marker, lock=None):
        if lock:
            (self.src/'uv.lock').write_text(lock)
        (self.src/'kid_agent/__main__.py').write_text(f'print({marker!r})\n')

    def commit(self, title):
        self.git('add', '.')
        self.git('commit','-m',title)
        return self.git('rev-parse','HEAD')

    def launch(self):
        return cli.cmd(str(self.home/'.local/bin/kid-agent'), capture=True).decode().strip()

    def uninstall_with_enter(self):
        tty = mock_open(read_data='\n')
        with patch.object(cli, 'open', tty, create=True):
            self.install.update('uninstall')
        tty().readline.assert_called_once_with()

    def test_install_noop_source_locked_rollback_active_use_and_uninstall(self):
        # No Pi, no credentials, no side effects on XDG game/config data.
        self.install.initial()
        self.assertEqual(self.launch(), 'release one')
        common = self.install.load()['releases'][self.first]['lock']
        self.assertEqual(self.install.update('update'), 'Already up to date.')
        self.version('release two')
        second = self.commit('source update')
        self.assertIn(second[:10], self.install.update('check'))
        self.assertEqual(self.launch(), 'release one')
        with self.install.locker.open() as active:
            fcntl.flock(active, fcntl.LOCK_SH)
            with self.assertRaisesRegex(ValueError,'Close Kid Agent'):
                self.install.update('update')
        self.install.update('update')
        self.assertEqual(self.install.load()['releases'][second]['lock'], common)
        self.assertEqual(self.launch(), 'release two')
        self.version('release three', 'changed lock')
        third = self.commit('dependency update')
        self.install.update('update')
        self.assertNotEqual(self.install.load()['releases'][third]['lock'], common)
        self.assertEqual(self.launch(), 'release three')
        out = cli.cmd(str(self.home/'.local/bin/kid-agent-update'), '--rollback', capture=True)
        self.assertIn(second[:10].encode(), out)
        self.assertEqual(self.launch(), 'release two')
        for p, raw in self.sensitive.items():
            self.assertEqual(p.read_bytes(), raw)
        self.uninstall_with_enter()
        self.assertFalse(self.install.receipt.exists())
        self.assertFalse((self.home/'.local/bin/kid-agent').exists())
        self.install.initial()
        self.assertEqual(self.launch(), 'release three')
        for p, raw in self.sensitive.items():
            self.assertEqual(p.read_bytes(), raw)

    def test_interrupted_staging_dirty_source_offline_and_non_fast_forward(self):
        self.install.initial()
        self.version('release two', 'new lock')
        new = self.commit('source update')
        with patch.object(self.install, 'check', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.install.update('update')
        self.assertEqual(self.launch(), 'release one')
        self.assertFalse((self.install.releases/new).exists())
        self.assertEqual(len(list(self.install.runtimes.iterdir())), 1)
        file = self.install.releases/self.first/'kid_agent/__main__.py'
        old = file.read_bytes()
        file.write_bytes(b'print("dirty")\n')
        with self.assertRaisesRegex(ValueError,'modified'):
            self.install.update('update')
        file.write_bytes(old)
        self.src.rename(self.src.with_name('offline'))
        with self.assertRaises(subprocess.CalledProcessError):
            self.install.update('update')
        self.assertEqual(self.launch(), 'release one')
        self.src.with_name('offline').rename(self.src)
        self.git('checkout', '--orphan', 'unrelated')
        self.version('not allowed')
        revision = self.commit('different history')
        self.git('branch', '--force', 'main', revision)
        with self.assertRaisesRegex(ValueError, 'not a fast-forward'):
            self.install.update('update')
        self.assertEqual(self.launch(), 'release one')

    def exercise_receipt_failure(self, *, changed_lock, replaced):
        self.install.initial()
        old = self.install.load()
        original = self.install.receipt.read_bytes()
        runtime = self.install.runtimes / old['releases'][self.first]['lock']
        inode = runtime.stat().st_ino
        self.version('release two', 'new lock' if changed_lock else None)
        second = self.commit('source update')
        if replaced:
            real = paths.sync_dir

            def sync(path):
                if path == self.install.root:
                    self.assertEqual(self.install.load()['current'], second)
                    raise OSError('directory sync failed after replace')
                real(path)

            # A persistent failure is reported; no selected artifact is deleted.
            with patch.object(paths, 'sync_dir', side_effect=sync), patch.object(cli, 'sync_dir', side_effect=sync):
                with self.assertRaisesRegex(ValueError, 'selected, but syncing it failed'):
                    self.install.update('update')
            self.assertEqual(self.launch(), 'release two')
            self.assertTrue((self.install.releases / second).is_dir())
            self.assertEqual(self.install.update('update'), 'Already up to date.')
        else:
            real = os.replace

            def replace(src, dest):
                if dest == self.install.receipt:
                    raise OSError('receipt replace failed')
                real(src, dest)

            with patch.object(os, 'replace', side_effect=replace), self.assertRaisesRegex(OSError, 'receipt replace failed'):
                self.install.update('update')
            self.assertEqual(self.install.receipt.read_bytes(), original)
            self.assertEqual(self.launch(), 'release one')
            self.assertEqual(list(self.install.releases.iterdir()), [self.install.releases / self.first])
            self.assertEqual(list(self.install.runtimes.iterdir()), [runtime])
            self.assertIn(second[:10], self.install.update('update'))
            self.assertEqual(self.launch(), 'release two')
        self.assertEqual(runtime.stat().st_ino, inode)
        self.assertEqual(len(list(self.install.runtimes.iterdir())), 2 if changed_lock else 1)
        self.install.update('rollback')
        self.assertEqual(self.launch(), 'release one')
        self.uninstall_with_enter()
        self.assertFalse(self.install.receipt.exists())
        for path, raw in self.sensitive.items():
            self.assertEqual(path.read_bytes(), raw)

    def test_receipt_failure_before_replace_with_reused_runtime(self):
        self.exercise_receipt_failure(changed_lock=False, replaced=False)

    def test_receipt_failure_before_replace_with_new_runtime(self):
        self.exercise_receipt_failure(changed_lock=True, replaced=False)

    def test_receipt_failure_after_replace_with_reused_runtime(self):
        self.exercise_receipt_failure(changed_lock=False, replaced=True)

    def test_receipt_failure_after_replace_with_new_runtime(self):
        self.exercise_receipt_failure(changed_lock=True, replaced=True)

    def test_transient_receipt_sync_failure_finishes_selected_update(self):
        self.install.initial()
        self.version('release two', 'new lock')
        self.commit('source update')
        real = paths.sync_dir
        failures = []

        def sync(path):
            if path == self.install.root and not failures:
                failures.append(path)
                raise OSError('transient receipt directory sync error')
            real(path)

        with patch.object(paths, 'sync_dir', side_effect=sync):
            self.assertIn('Updated to', self.install.update('update'))
        self.assertEqual(failures, [self.install.root])
        self.assertEqual(self.launch(), 'release two')
        self.uninstall_with_enter()

    def test_ambiguous_receipt_leaves_all_staging_alone(self):
        self.install.initial()
        self.version('release two', 'new lock')
        second = self.commit('source update')

        def ambiguous(_):
            self.install.receipt.write_bytes(b'unreadable receipt')
            raise KeyboardInterrupt

        with patch.object(self.install, '_write_receipt', side_effect=ambiguous), self.assertRaisesRegex(ValueError, 'verify the install receipt'):
            self.install.update('update')
        self.assertTrue((self.install.releases / second).is_dir())
        self.assertEqual(len(list(self.install.runtimes.iterdir())), 2)

    def test_replaced_release_leaves_all_staging_alone(self):
        self.install.initial()
        self.version('release two', 'new lock')
        second = self.commit('source update')
        target = self.install.releases / second

        def ambiguous(_):
            target.rename(self.root / 'moved release')
            target.mkdir()
            (target / 'unowned').write_text('leave me')
            raise OSError('receipt write failed')

        with patch.object(self.install, '_write_receipt', side_effect=ambiguous), self.assertRaisesRegex(ValueError, 'verify ownership'):
            self.install.update('update')
        self.assertEqual((target / 'unowned').read_text(), 'leave me')
        self.assertEqual(len(list(self.install.runtimes.iterdir())), 2)
        self.assertEqual(self.launch(), 'release one')

    def test_archive_limit_does_not_replace_selected_release_or_touch_private_data(self):
        self.assertEqual(cli.ARCHIVE_LIMIT, 96 * 1024 * 1024)
        self.install.initial()
        self.version('new release')
        with (self.src / 'payload.bin').open('wb') as stream:
            stream.truncate(768 * 1024)
        second = self.commit('large fixture')
        receipt = self.install.receipt.read_bytes()
        with patch.object(cli, 'ARCHIVE_LIMIT', 512 * 1024):
            with self.assertRaisesRegex(ValueError, 'Release archive too large'):
                self.install.update('update')
        self.assertEqual(self.install.receipt.read_bytes(), receipt)
        self.assertEqual(set(p.name for p in self.install.releases.iterdir()), {self.first})
        self.assertEqual(self.launch(), 'release one')
        with patch.object(cli, 'ARCHIVE_LIMIT', 2 * 1024 * 1024):
            self.install.update('update')
        self.assertEqual(self.install.load()['current'], second)
        self.assertEqual(self.launch(), 'new release')
        self.install.update('rollback')
        self.assertEqual(self.launch(), 'release one')
        self.uninstall_with_enter()
        for path, data in self.sensitive.items():
            self.assertEqual(path.read_bytes(), data)

    def test_private_uv_install_changed_lock_update_and_uninstall(self):
        fake = self.bin / 'uv'
        fake.rename(self.bin / 'fixture-uv')
        os.environ['PATH'] = f'{self.bin}:/usr/bin:/bin'
        # An old PATH tool must not block the private fallback or be overwritten.
        fake.write_text('#!/bin/sh\necho "uv 0.9.0"\n')
        fake.chmod(0o755)
        curl = self.bin / 'curl'
        curl.write_text('''#!/bin/sh
for dest do :; done
printf '%s\\n' 'mkdir -p "$UV_UNMANAGED_INSTALL"' 'cp "$(command -v fixture-uv)" "$UV_UNMANAGED_INSTALL/uv"' > "$dest"
''')
        curl.chmod(0o755)
        for answer in ('n\n', ''):
            with patch('builtins.open', mock_open(read_data=answer)), self.assertRaisesRegex(ValueError, 'cancelled'):
                self.install.initial()
            self.assertFalse(self.install.private_uv.exists())
        with patch('builtins.open', mock_open(read_data='\n')):
            self.install.initial()
        curl.unlink()
        self.version('release two', 'changed lock')
        self.commit('changed dependencies')
        self.install.update('update')
        self.assertEqual(self.launch(), 'release two')
        for answer in ('n\n', ''):
            with patch.object(cli, 'open', mock_open(read_data=answer), create=True), self.assertRaisesRegex(ValueError, 'cancelled'):
                self.install.update('uninstall')
            self.assertTrue(self.install.private_uv.exists())
            self.assertEqual(self.launch(), 'release two')
        self.uninstall_with_enter()
        self.assertFalse(self.install.private_uv.exists())
        self.assertTrue(fake.exists())

    def test_gui_update_only_for_active_release_and_after_launcher_unlocks(self):
        self.install.initial()
        source = self.install.releases / self.first
        self.assertFalse(gui_update.standalone(self.install, SOURCE))
        self.assertTrue(gui_update.standalone(self.install, source))
        self.assertFalse(gui_update.check(self.install, source))
        receipt_before = self.install.receipt.read_bytes()
        self.version('release two')
        self.commit('gui update')
        with self.install.locker.open('rb') as lease:
            fcntl.flock(lease, fcntl.LOCK_SH)
            self.assertTrue(gui_update.check(self.install, source))
            self.assertEqual(self.install.receipt.read_bytes(), receipt_before)
            with self.assertRaisesRegex(ValueError, 'still running'):
                gui_update.update(self.install, source, timeout=0)
        self.assertEqual(self.launch(), 'release one')
        self.assertIn('Updated to', gui_update.update(self.install, source))
        self.assertFalse(gui_update.standalone(self.install, source))
        active = self.install.releases / self.install.load()['current']
        self.assertEqual(gui_update.update(self.install, active), 'Already up to date.')
        self.src.rename(self.src.with_name('offline'))
        with self.assertRaises(ValueError):
            gui_update.update(self.install, active)
        self.assertEqual(self.launch(), 'release two')
        self.install.external_paths()[1].write_text('not the installed updater')
        self.assertFalse(gui_update.standalone(self.install, active))
        for p, raw in self.sensitive.items():
            self.assertEqual(p.read_bytes(), raw)

    @unittest.skipUnless(shutil.which('gtk-update-icon-cache'), 'GTK icon cache utility required')
    def test_install_and_uninstall_refresh_existing_user_icon_cache(self):
        theme = self.root / 'data/icons/hicolor'
        for sub in ('scalable/apps', '512x512/apps'):
            (theme / sub).mkdir(parents=True)
        other = theme / 'scalable/apps/other.svg'
        shutil.copyfile(SOURCE / 'kid_agent/resources/icons/com.mcglaw.KidAgent.svg', other)
        subprocess.run(['gtk-update-icon-cache', '--force', '--ignore-theme-index', theme], check=True)
        cache = theme / 'icon-theme.cache'
        self.assertNotIn(b'com.mcglaw.KidAgent', cache.read_bytes())
        self.install.initial()
        self.assertIn(b'com.mcglaw.KidAgent', cache.read_bytes())
        self.uninstall_with_enter()
        self.assertNotIn(b'com.mcglaw.KidAgent', cache.read_bytes())
        self.assertIn(b'other', cache.read_bytes())

    def test_changed_icons_resume_then_rollback_without_adopting_edits(self):
        self.install.initial()
        icons = self.install.external_paths()[3:]
        original = [p.read_bytes() for p in icons]
        changed = [raw + b'\n' for raw in original]
        for path, raw in zip(icons, changed):
            (self.src / 'kid_agent/resources/icons' / path.name).write_bytes(raw)
        self.commit('replace all icons')
        real = cli.atomic

        def interrupt(path, *args):
            if path == icons[1]:
                raise OSError('interrupted icon installation')
            real(path, *args)

        with patch.object(cli, 'atomic', side_effect=interrupt), self.assertRaisesRegex(OSError, 'interrupted icon'):
            self.install.update('update')
        self.assertEqual([p.read_bytes() for p in icons], changed[:1] + original[1:])
        icons[2].write_bytes(b'local edit')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.install.update('update')
        self.assertEqual(icons[2].read_bytes(), b'local edit')
        icons[2].write_bytes(original[2])
        with patch.object(self.install, 'refresh_icon_cache') as refresh:
            self.install.update('check')
            refresh.assert_not_called()
            self.install.update('update')
            refresh.assert_called_once_with()
        self.assertNotIn('pending_icons', self.install.load())
        self.assertEqual([p.read_bytes() for p in icons], changed)
        self.install.update('rollback')
        self.assertEqual([p.read_bytes() for p in icons], original)
        self.uninstall_with_enter()

    def test_never_adopt_existing_launcher(self):
        p = self.install.external_paths()[0]
        p.parent.mkdir(parents=True)
        p.write_text('not owned')
        with self.assertRaisesRegex(ValueError, 'not owned'):
            self.install.initial()
        self.assertEqual(p.read_text(), 'not owned')
