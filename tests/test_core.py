import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from kid_agent.agent import pi
from kid_agent.agent.policy import ROLES, worker_tools
from kid_agent.games.catalog import Approval, DirectChange, GameCatalog, Plan, SNAKE_ID, StaleBase
from kid_agent.games.files import FileBroker, snapshot, validate
from kid_agent.paths import encode
from kid_agent.settings import Preferences
from kid_agent.ui.markdown import parts

PLAN = Plan('Jumping frogs', 'Catch the star.', 'Press Space to jump.', 'Press Space and see the frog jump.',
            'Add a frog and a star.', 'Draw a lime frog.\nThe star wiggles when you catch it.')
GAME = {'index.html': b'<!doctype html><title>Jumping frogs</title><main>Press Space to jump</main>'}


class GameTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.catalog = GameCatalog(self.root / 'projects')

    def test_blank_and_owned_sample_approval_keep_restore(self):
        snake, = self.catalog.projects(kept_only=True)[0]
        starting = snapshot(snake.files)
        blank = self.catalog.create(PLAN.title)
        for game, count in ((blank, 1), (snake, 2)):
            before = snapshot(game.files)
            approval = Approval.bind(game, before, 'test/builder', PLAN)
            self.assertEqual(before, self.catalog.base(approval))
            self.assertEqual(len(self.catalog.projects(kept_only=True)[0]), count)
            worker = FileBroker(before)
            worker.call('write_file', {'path': 'index.html','text': GAME['index.html'].decode()})
            self.assertEqual(snapshot(game.files), before)
            worker.call('submit_preview', {})
            with self.assertRaisesRegex(ValueError, 'submitted'):
                worker.call('delete_file', {'path': 'game.js'})
            previous = self.catalog.keep(approval, worker.files, message='Made a jumping frog')
            self.assertNotEqual(previous.revision, game.revision)
            self.assertTrue(game.files.is_dir())
            updated = self.catalog.keep(Approval.bind(previous, snapshot(previous.files), 'test/builder', PLAN),
                                        {**GAME, 'index.html': GAME['index.html'] + b'<!-- next -->'}, message='Changed the frog')
            review = self.catalog.versions(updated.id, updated.revision)
            restored, content = self.catalog.restore(updated.id, updated.revision, review.entries[1].number, receipt=review.receipt)
            self.assertNotEqual(restored.revision, previous.revision)
            self.assertEqual(snapshot(restored.files), content)
            self.assertEqual(content, snapshot(previous.files))
            self.assertEqual(snapshot(snake.files), starting)
            data = self.catalog.read(game.id)[1]
            self.assertEqual(data['revisions'][restored.revision]['restored_from'], previous.revision)
            self.assertNotIn('playtest', data['revisions'][restored.revision])
            self.assertNotIn('license', data['revisions'][restored.revision])
            self.assertEqual(previous.id, game.id)
            self.assertEqual(data['provenance'].get('license'), 'CC0-1.0' if game.id == SNAKE_ID else None)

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

    def test_direct_change_freezes_candidate_merges_only_proposed_lines_and_retains_history(self):
        game, = self.catalog.projects(kept_only=True)[0]
        files = snapshot(game.files)
        raw = '  Use  W to go up.  '
        request = DirectChange(raw)
        self.assertEqual(request.instruction, 'Use  W to go up.')
        for invalid in (' ', 'a' * 6001, None):
            with self.assertRaises(ValueError):
                DirectChange(invalid)
        draft = self.catalog.create()
        with self.assertRaisesRegex(ValueError, 'Save the game'):
            Approval.bind(draft, snapshot(draft.files), 'test/builder', request)
        approval = Approval.bind(game, files, 'test/builder', request)
        manifest = game.files.parent.parent / 'project.json'
        before = manifest.read_bytes()
        credit = (manifest.parent / 'UPSTREAM.txt').read_bytes()
        worker = FileBroker(files, card=approval.card)
        guided = worker_tools(direct=False)
        direct = worker_tools(direct=True)
        self.assertEqual(set(direct), set(guided))
        self.assertEqual(len(direct), 8)
        self.assertIn('replace_text', direct)
        self.assertEqual(ROLES['create-worker']['submit_preview'][1]['properties'], {'commit_note': {'type': 'string', 'maxLength': 72}})
        self.assertEqual(direct['submit_preview'][1]['required'], [])
        for proposal in ({'bad': '?'}, {'title': ' '}, {'title': 'a' * 71}, {'goal': '!' * 241},
                         {'controls': 'x' * 241}, {'controls': 4}, {'title': 'a\nb'}, {'goal': 'a\u2028b'}):
            with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                worker.call('submit_preview', proposal)
            self.assertIsNone(worker.candidate)
        with self.assertRaises(ValueError):
            FileBroker(files).call('submit_preview', {'title': 'Not approved'})
        with self.assertRaises(ValueError):
            self.catalog.keep(Approval.bind(game, files, 'test/builder', PLAN), files, proposed={'title': 'Not approved'})
        worker.files['index.html'] = b'not an HTML document'
        with self.assertRaises(ValueError):
            worker.call('submit_preview', {})
        self.assertIsNone(worker.candidate)
        worker.files.update(GAME)
        submitted = {'controls': ' Press W. ', 'title': game.title}
        worker.call('submit_preview', submitted)
        submitted['controls'] = 'Changed after submit'
        worker.files.clear()
        candidate = worker.candidate
        self.assertEqual(dict(candidate.card_changes), {'controls': 'Press W.'})
        self.assertEqual(candidate.files['index.html'], GAME['index.html'])
        with self.assertRaises(TypeError):
            candidate.card_changes['title'] = 'New title'
        self.assertEqual(manifest.read_bytes(), before)
        with patch('kid_agent.games.catalog.atomic', side_effect=OSError('disk full')):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.catalog.keep(approval, candidate.files, proposed=candidate.card_changes, message='Changed the controls')
        self.assertEqual(manifest.read_bytes(), before)
        self.assertEqual(list(game.files.parent.iterdir()), [game.files])
        saved = self.catalog.keep(approval, candidate.files, proposed=candidate.card_changes, message='Changed the controls')
        self.assertEqual((saved.id, saved.title, saved.goal, saved.controls), (game.id, game.title, game.goal, 'Press W.'))
        self.assertEqual(snapshot(game.files), files)
        row = self.catalog.read(saved.id)[1]['revisions'][saved.revision]
        self.assertEqual(row['parent'], game.revision)
        self.assertEqual(row['approved_change'], approval.digest)
        self.assertNotIn('approved_plan', row)
        self.assertNotIn(request.instruction.encode(), manifest.read_bytes())
        self.assertEqual((manifest.parent / 'UPSTREAM.txt').read_bytes(), credit)
        with self.assertRaises(StaleBase):
            self.catalog.keep(approval, candidate.files, proposed=candidate.card_changes)
        reviewed = self.catalog.versions(saved.id, saved.revision)
        restored, content = self.catalog.restore(saved.id, saved.revision, 1, receipt=reviewed.receipt)
        self.assertEqual((restored.id, restored.title, restored.goal, restored.controls), (game.id, game.title, game.goal, game.controls))
        self.assertEqual(content, files)
        self.assertNotEqual(restored.revision, game.revision)

    def test_direct_approval_detects_edits_to_files_or_card_even_during_save(self):
        game, = self.catalog.projects(kept_only=True)[0]
        files = snapshot(game.files)
        approval = Approval.bind(game, files, 'test/builder', DirectChange('Make the apples blue'))
        original = files['index.html']
        index = game.files / 'index.html'
        index.write_bytes(original + b'<!-- newer -->')
        with self.assertRaises(StaleBase):
            self.catalog.base(approval)
        index.write_bytes(original)
        import kid_agent.games.catalog as catalog_module
        manifest = game.files.parent.parent / 'project.json'
        current, data = self.catalog.read(game.id)
        data['revisions'][current.revision]['goal'] = 'A new goal from another editor.'
        real_materialize = catalog_module.materialize

        def edit_while_saving(path, content):
            real_materialize(path, content)
            manifest.write_bytes(encode(data))

        with patch.object(catalog_module, 'materialize', side_effect=edit_while_saving):
            with self.assertRaises(StaleBase):
                self.catalog.keep(approval, GAME, message='Updated the game')
        self.assertEqual(manifest.read_bytes(), encode(data))
        self.assertEqual(list(game.files.parent.iterdir()), [game.files])
        self.assertEqual(snapshot(game.files), files)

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
    def test_tables_keep_readable_cell_ranges_and_ignore_literal_examples(self):
        source = ('A | B alone\n\n```text\n| No | Table |\n| --- | --- |\n```\n\n'
                  '| Name | Note | Empty |\n| :--- | ---: | --- |\n'
                  r'| **🦊** | [A\|B](https://wrong.test/) [1] | |')
        layouts = []
        spans = parts(source, tables=layouts)
        text = ''.join(value for value, _ in spans)
        (_, _, rows), = layouts
        self.assertEqual([[text[a:b] for a, b in row] for row in rows],
                         [['Name', 'Note', 'Empty'], ['🦊', 'A|B', '']])
        self.assertIn('| No | Table |', text)
        self.assertNotIn('wrong.test', text)
        self.assertNotIn('[1]', text)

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

    def test_settings_require_model_selection_and_preserve_unavailable(self):
        with TemporaryDirectory() as home, patch.dict(os.environ, {'XDG_CONFIG_HOME':home}):
            self.assertEqual(Preferences.load().age, 10)
            self.assertFalse(Preferences.load().authorized('test/missing'))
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

    def test_shared_folder_preferences_round_trip_without_migrating_old_settings(self):
        with TemporaryDirectory() as home, patch.dict(os.environ, {'XDG_CONFIG_HOME': home}):
            folder = str(Path(home) / 'Kelly games')
            initial = Preferences(age=11, tutor='test/tutor', learn_voice='easton')
            initial.save()
            path = Path(home) / 'kid-agent/settings.json'
            original = path.read_bytes()
            self.assertNotIn(b'games_folder', original)
            self.assertEqual(Preferences.load(), initial)
            self.assertEqual(path.read_bytes(), original)
            for bad in ('relative/path', 'https://dropbox.com/folder', ''):
                with self.assertRaises(ValueError):
                    Preferences(games_folder=bad, games_identity='c' * 32)
            shared = Preferences(age=11, tutor='test/tutor', learn_voice='easton',
                                 games_folder=folder, games_identity='c' * 32)
            shared.save()
            self.assertEqual(Preferences.load(), shared)
            initial.save()
            self.assertEqual(path.read_bytes(), original)
            newer = encode({'schema': 999, 'games_folder': folder})
            path.write_bytes(newer)
            with self.assertRaises(ValueError):
                shared.save()
            self.assertEqual(path.read_bytes(), newer)

    def test_retired_switches_ignored_without_rewriting_legacy_settings(self):
        with TemporaryDirectory() as home, patch.dict(os.environ, {'HOME': home, 'XDG_CONFIG_HOME': home}):
            path = Path(home) / 'kid-agent/settings.json'
            path.parent.mkdir(mode=0o700)
            old = dict(age=11, tutor='test/old', planner='test/plan', builder='test/build',
                       tutor_thinking='medium',
                       planner_thinking='high', builder_thinking='max')
            legacy = encode({'schema': 1, 'online': False, 'eligible_models': [], 'retired_option': True, **old})
            path.write_bytes(legacy)
            self.assertEqual(Preferences.load(), Preferences(**old))
            self.assertEqual(path.read_bytes(), legacy)
            updated = Preferences.load()
            self.assertTrue(updated.authorized(updated.tutor))
            updated.save()
            self.assertEqual(Preferences.load(), updated)
            self.assertFalse(updated.remember_create_desktop)
            self.assertEqual(path.read_bytes(), encode({'schema': 1, **old, 'learn_voice': 'zoey',
                                                        'remember_create_desktop': False}))
            for unknown in ('unknown', None, ['zoey']):
                raw = encode({'schema': 1, **old, 'learn_voice': unknown})
                path.write_bytes(raw)
                self.assertEqual(Preferences.load(), updated)
                self.assertEqual(path.read_bytes(), raw)
            with self.assertRaisesRegex(ValueError, 'Invalid reasoning'):
                Preferences(tutor_thinking='--tools')


class PiDiscoveryTests(unittest.TestCase):
    def test_remember_create_desktop_requires_boolean_and_installed_create_extension(self):
        from kid_agent.agent.bridge import Bridge
        from kid_agent.agent.pi import PERSIST_DESKTOP, agent_env
        from kid_agent.player.launch import player_environment

        for value in (0, 1, 'true', None):
            with self.assertRaisesRegex(ValueError, 'on or off'):
                Preferences(remember_create_desktop=value)
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {PERSIST_DESKTOP: 'inherited'}), \
                patch('kid_agent.agent.bridge.executable', return_value='/fixture/pi'), patch('kid_agent.agent.bridge.Thread'):
            fixture = Path(tmp)
            extension = fixture / 'npm/node_modules/@avifen/computer-use-linux/pi/extension/index.ts'
            self.assertNotIn(PERSIST_DESKTOP, agent_env(fixture, '/fixture/pi'))  # Also used by model discovery.
            self.assertNotIn(PERSIST_DESKTOP, player_environment())
            for installed in (False, True):
                if installed:
                    extension.parent.mkdir(parents=True)
                    extension.touch()
                for remember in (False, True):
                    for role, variant in (('learn-tutor', None), ('learn-starters', None), ('create-planner', None),
                                          ('create-worker', None), ('create-worker', 'import')):
                        with self.subTest(installed=installed, role=role, variant=variant, remember=remember):
                            bridge = Bridge(role, 'test/model', 10, None, None, source=fixture, variant=variant,
                                            remember_desktop=remember)
                            try:
                                expected = '1' if installed and remember and role.startswith('create-') else None
                                self.assertEqual(bridge.desktop, extension.resolve() if installed and role.startswith('create-') else None)
                                self.assertEqual(bridge.env.get(PERSIST_DESKTOP), expected)
                                if variant:
                                    self.assertFalse({'list_windows', 'screenshot', 'setup_accessibility'} & bridge.tools.keys())
                                    self.assertNotIn('computer_use_linux_*', bridge.argv[-1])
                            finally:
                                bridge.listener.close()
                                bridge.tmp.cleanup()

    def test_model_discovery_without_version_support(self):
        with TemporaryDirectory() as tmp:
            program = Path(tmp) / 'pi'
            program.write_text('#!/bin/sh\nfor arg do case "$arg" in --version|--agent-dir) exit 2;; esac; done\n'
                               '[ -f "$PI_CODING_AGENT_DIR/settings.json" ] || exit 3\n'
                               'for arg do [ "$arg" != --list-models ] || { '
                               'printf "%s\\n" "provider model thinking" "local sample no"; exit 0; }; done\nexit 2\n')
            program.chmod(0o700)
            with patch.dict(os.environ, {'PATH': tmp, 'PI_CODING_AGENT_DIR': tmp}):
                self.assertEqual(pi.models(), {'local/sample': False})

    def test_catalog_reports_reasoning_and_ignores_non_table_text(self):
        output = ('Before table, not a model\nprovider model context max-out thinking images\n'
                  'zed family/talk 2K 1K no no\nalpha reason 32K 8K yes yes\n'
                  'alpha !invalid 32K 8K yes yes\n')
        self.assertEqual(list(pi.parse_models(output).items()), [('alpha/reason', True), ('zed/family/talk', False)])
        self.assertEqual(pi.parse_models('No models available. Sign in to Pi.\n'), {})
        with self.assertRaisesRegex(pi.PiError, 'unrecognized model list'):
            pi.parse_models('Something unexpected\n')

    def test_cached_catalog_is_fresh_and_private_for_discovery_and_execution(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / 'models-store.json'
            entries = {'fireworks': {'models': [{'id': 'family/new'}], 'lastModified': 123},
                       'openai': {'models': [{'id': 'new'}], 'etag': 'first'}}
            store.write_bytes(encode(entries))
            discovery, _ = pi.prepare(root / 'list', source=root)
            snapshot = discovery / store.name
            self.assertEqual(json.loads(snapshot.read_bytes()), entries)
            self.assertFalse(snapshot.samefile(store))

            entries['fireworks']['lastModified'] = 456
            store.write_bytes(encode(entries))
            session, _ = pi.prepare(root / 'run', 'fireworks/family/new', root)
            cache = session / store.name
            self.assertEqual(json.loads(cache.read_bytes()), {'fireworks': entries['fireworks']})
            cache.write_bytes(b'{}')
            self.assertEqual(json.loads(store.read_bytes()), entries)
            self.assertEqual(json.loads(snapshot.read_bytes())['fireworks']['lastModified'], 123)

    def test_invalid_optional_store_does_not_block_custom_models(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'models-store.json').write_bytes(b'{')
            config = {'providers': {'local': {'apiKey': 'LOCAL_KEY'}}}
            (root / 'models.json').write_bytes(encode(config))
            profile, _ = pi.prepare(root / 'run', 'local/sample', root)
            self.assertFalse((profile / 'models-store.json').exists())
            self.assertEqual(json.loads((profile / 'models.json').read_bytes()), config)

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

    def test_private_profile_selects_builtin_themes_without_inheriting_parent_settings(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'trusted'
            source.mkdir()
            parent_settings = {'theme': 'system', 'quietStartup': True, 'defaultModel': 'parent-model'}
            (source / 'settings.json').write_bytes(encode(parent_settings))

            profile, _ = pi.prepare(root / 'run', source=source)

            settings = json.loads((profile / 'settings.json').read_bytes())
            self.assertEqual(settings['theme'], 'light/dark')
            self.assertFalse(settings['quietStartup'])
            self.assertNotIn('defaultModel', settings)
            self.assertEqual(json.loads((source / 'settings.json').read_bytes()), parent_settings)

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
                env = pi.agent_env(home / 'isolated', program)
                self.assertEqual(env['PATH'].split(os.pathsep), [str(managed), str(normal_bin)])
                self.assertEqual(env['PI_CODING_AGENT_DIR'], str(home / 'isolated'))
                self.assertNotIn('PI_SESSION_FILE', env)
                (normal_bin / 'pi').touch(mode=0o700)
                self.assertEqual(pi.executable(), str(normal_bin / 'pi'))
                self.assertEqual(pi.agent_env(home / 'isolated', pi.executable())['PATH'], str(normal_bin))
