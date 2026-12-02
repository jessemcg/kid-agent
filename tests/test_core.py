import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kid_agent.agent import pi
from kid_agent.games.catalog import Approval, GameCatalog, Plan
from kid_agent.games.files import FileBroker, fingerprint, snapshot, validate
from kid_agent.paths import encode
from kid_agent.settings import Preferences, WIKIPEDIA_MODES
from kid_agent.ui.markdown import parts

PLAN = Plan('Jumping frogs', 'Catch the star.', 'Press Space to jump.', 'Press Space and see the frog jump.', 'Add a frog and a star.')
GAME = {'index.html': b'<!doctype html><title>Jumping frogs</title><main>Press Space to jump</main>'}


class GameTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = GameCatalog(self.root / 'projects')

    def test_blank_remix_approval_keep_restore_and_start_immutability(self):
        starter = next(self.catalog.starters())
        starting = snapshot(starter.files)
        for template in (None, starter):
            game = self.catalog.create(template)
            before = snapshot(game.files)
            approval = Approval.bind(game, before, 'test/builder', PLAN)
            self.assertEqual(before, self.catalog.base(approval))
            self.assertEqual(self.catalog.projects(kept_only=True)[0], [] if template is None else [previous])
            worker = FileBroker(before)
            worker.call('write_file', {'path': 'index.html','text': GAME['index.html'].decode()})
            self.assertEqual(snapshot(game.files), before)
            worker.call('submit_preview', {})
            with self.assertRaisesRegex(ValueError, 'submitted'):
                worker.call('delete_file', {'path': 'game.js'})
            previous = self.catalog.keep(approval, worker.files)
            self.assertNotEqual(previous.revision, game.revision)
            self.assertTrue(game.files.is_dir())
            updated = self.catalog.keep(Approval.bind(previous, snapshot(previous.files), 'test/builder', PLAN), GAME)
            restored = self.catalog.restore(updated.id, updated.revision, previous.revision)
            self.assertEqual(restored.revision, previous.revision)
            self.assertEqual(snapshot(starter.files), starting)
            data = self.catalog.read(game.id)[1]
            self.assertEqual(data['revisions'][restored.revision]['playtest'], 'manual')
            self.assertNotIn('license', data if template is None else data['revisions'][restored.revision])

    def test_conflict_and_failed_publish_leave_previous_revision(self):
        game = self.catalog.create()
        files = snapshot(game.files)
        approval = Approval.bind(game, files, 'test/builder', PLAN)
        with patch('kid_agent.games.catalog.atomic', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.catalog.keep(approval, GAME)
        self.assertEqual(self.catalog.read(game.id)[0], game)
        self.assertEqual(len(list(game.files.parent.iterdir())), 1)
        sentinel = b'<html><body>Edited in the file manager</body></html>'
        (game.files/'index.html').write_bytes(sentinel)
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.catalog.keep(approval, GAME)
        self.assertEqual((game.files/'index.html').read_bytes(), sentinel)

    def test_paths_assets_and_role_broker_reject_untrusted_files(self):
        game = self.catalog.create()
        broker = FileBroker(snapshot(game.files))
        for name in ('../other/index.html', '.pi/pwn.js', '/etc/passwd', 'license.json', 'project.json', 'run.sh', 'assets/picture.png'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                broker.call('write_file', {'path': name, 'text':'x'})
        for body in (b'<html><script src="https://one.test/main.js"></script>', b'<html><img src="unknown.png">', b'<html><meta http-equiv=refresh>'):
            with self.assertRaises(ValueError):
                validate({'index.html': body})
        secret = self.root/'secret'
        secret.write_bytes(b'not a game asset')
        link = game.files/'door.js'
        link.symlink_to(secret)
        with self.assertRaises((ValueError, OSError)):
            snapshot(game.files)
        link.unlink()
        os.link(secret, link)
        with self.assertRaises(ValueError):
            snapshot(game.files)
        link.unlink()
        os.mkfifo(link)
        with self.assertRaises(ValueError):
            snapshot(game.files)

    def test_schema_rejected_without_rewriting(self):
        game = self.catalog.create()
        p = game.files.parent.parent/'project.json'
        raw = encode({'schema': 2})
        p.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'Unsupported manifest'):
            self.catalog.read(game.id)
        self.assertEqual(p.read_bytes(), raw)


class LearnTests(unittest.TestCase):
    def test_renderer_never_loads_links_or_numeric_cites(self):
        spans = parts('# Hi\n\n**Sun** and *moon* [1] [9]\n\n![remote](https://wrong.test/anything)\n\n[Some label](https://wrong.test/)\n\n`is code`\n\n> a quote\n\n1. house')
        result = ''.join(value for value, _ in spans)
        self.assertNotIn('[1]', result)
        self.assertNotIn('[9]', result)
        self.assertNotIn('wrong.test', result)
        self.assertNotIn('remote', result)
        self.assertIn(('Sun', ('strong',)), spans)
        self.assertIn(('a quote', ('quote',)), spans)
        self.assertIn(('is code', ('code',)), spans)

    def test_settings_default_off_preserve_unavailable_and_check_eligibility(self):
        with TemporaryDirectory() as home, patch.dict(os.environ, {'XDG_CONFIG_HOME':home}):
            self.assertEqual(Preferences.load().age, 10)
            self.assertFalse(Preferences.load().online)
            with self.assertRaises(ValueError):
                Preferences(tutor='test/missing', online=True)
            p = Preferences(tutor='test/missing')
            p.save()
            self.assertEqual(Preferences.load(), p)
            path = Path(home)/'kid-agent/settings.json'
            path.write_bytes(encode({'schema':9}))
            with self.assertRaises(ValueError):
                Preferences.load()
            with self.assertRaises(ValueError):
                p.save()
            self.assertEqual(path.read_bytes(), encode({'schema':9}))

    def test_legacy_settings_default_to_off_and_new_efforts_round_trip(self):
        with TemporaryDirectory() as home, patch.dict(os.environ, {'HOME': home, 'XDG_CONFIG_HOME': home}):
            path = Path(home) / 'kid-agent/settings.json'
            path.parent.mkdir(mode=0o700)
            old = dict(age=11, online=True, tutor='test/old', planner='test/plan', builder='test/build',
                       eligible_models=('test/old', 'test/plan', 'test/build'), tutor_thinking='medium',
                       planner_thinking='high', builder_thinking='max')
            legacy = encode({'schema': 1, **old, **dict.fromkeys(('web_pictures', 'brave_pictures', 'tavily', 'tavily_pictures'), True)})
            path.write_bytes(legacy)
            self.assertEqual(Preferences.load(), Preferences(**old))
            self.assertEqual(path.read_bytes(), legacy)
            for mode in WIKIPEDIA_MODES:
                updated = Preferences(tutor=old['tutor'], tutor_thinking='medium', wikipedia=mode)
                updated.save()
                self.assertEqual(Preferences.load(), updated)
                self.assertFalse(updated.authorized(updated.tutor))  # consent doesn't enable a Tutor
                self.assertEqual((updated.articles, updated.pictures), (mode != 'off', mode == 'articles-and-pictures'))
            with self.assertRaisesRegex(ValueError, 'Invalid reasoning'):
                Preferences(tutor_thinking='--tools')
            with self.assertRaisesRegex(ValueError, 'Choose at least one'):
                Preferences(online=True, eligible_models=('test/old',))


class PiDiscoveryTests(unittest.TestCase):
    def test_catalog_reports_reasoning_and_ignores_non_table_text(self):
        output = ('Before table, not a model\nprovider model context max-out thinking images\n'
                  'zed family/talk 2K 1K no no\nalpha reason 32K 8K yes yes\n'
                  'alpha !invalid 32K 8K yes yes\n')
        self.assertEqual(list(pi.parse_models(output).items()), [('alpha/reason', True), ('zed/family/talk', False)])
        self.assertEqual(pi.parse_models('No models available. Sign in to Pi.\n'), {})
        with self.assertRaisesRegex(pi.PiError, 'unrecognized model list'):
            pi.parse_models('Something unexpected\n')

    def test_private_profile_reuses_only_installed_pi_helpers(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'trusted'
            cache = source / 'bin'
            cache.mkdir(parents=True)
            for name in ('fd', 'rg', 'other'):
                helper = cache / name
                helper.touch(mode=0o700)
            profile, _ = pi.prepare(root / 'run', source=source)
            self.assertEqual(sorted(p.name for p in (profile / 'bin').iterdir()), ['fd', 'rg'])
            self.assertTrue((profile / 'bin/fd').samefile(cache / 'fd'))

    def test_managed_pi_can_run_without_shell_path(self):
        with TemporaryDirectory() as folder:
            home = Path(folder)
            normal_bin = home / 'bin'
            normal_bin.mkdir()
            with patch.dict(os.environ, {'HOME': folder, 'PATH': str(normal_bin), 'PI_SESSION_FILE': 'parent'}):
                with self.assertRaisesRegex(pi.PiError, 'Could not find Pi'):
                    pi.executable()
                managed = pi.managed_bin()
                managed.mkdir(parents=True)
                for command in ('node', 'pi'):
                    path = managed / command
                    path.touch(mode=0o700)
                program = pi.executable()
                self.assertEqual(program, str(managed / 'pi'))
                with patch.dict(os.environ, TAVILY_API_KEY='test-key'):
                    env = pi.agent_env(home / 'isolated', program)
                self.assertNotIn('TAVILY_API_KEY', env)
                self.assertEqual(env['PATH'].split(os.pathsep), [str(managed), str(normal_bin)])
                self.assertEqual(env['PI_CODING_AGENT_DIR'], str(home / 'isolated'))
                self.assertNotIn('PI_SESSION_FILE', env)
                (normal_bin / 'pi').touch(mode=0o700)
                self.assertEqual(pi.executable(), str(normal_bin / 'pi'))
                self.assertEqual(pi.agent_env(home / 'isolated', pi.executable())['PATH'], str(normal_bin))
