"""Offline source protocol, staging, and first publication fixtures."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic
import unittest
from unittest.mock import patch
from uuid import uuid4

from kid_agent.agent.policy import ROLES, prompt, worker_tools
from kid_agent.games import github
from kid_agent.games.catalog import Approval, DirectChange, GameCatalog, LibraryError, _rename_new
from kid_agent.games.cover import PATH as COVER
from kid_agent.games.files import COUNT, FILE, TOTAL, IMPORT_CREDITS, FileBroker, snapshot
from kid_agent.games.github import API, RAW, GitHubSource, parse_link
from kid_agent.games.import_game import ImportBuild, MANUAL

LINK = 'https://github.com/fixtures/space-garden'
COMMIT, TREE = 'a' * 40, 'b' * 40
SCRIPT = b'/* Editable game source \xc2\xa9 Fixture Artist. */\n' + b'// Padding for the large-script test.\n' * 1500 + b'''const label = document.querySelector('output');
let score = 0;
function display() { label.textContent = `Seeds: ${score}`; }
const award = 'broken';
document.querySelector('#seed').onclick = () => { if (award !== 'broken') score++; display(); };
document.querySelector('#reset').onclick = () => { score = 0; display(); };
display();
'''
HTML = b'''<!doctype html><html><body><h1>Space Garden</h1>
<button id="seed">Plant seed</button><button id="reset">Restart</button>
<output>Seeds: 0</output><script src="garden.js"></script></body></html>'''
PNG = b'\x89PNG\r\n\x1a\n\xff\x00\x12\xfe'
SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 240"><rect width="320" height="240" fill="#243845"/><circle cx="160" cy="120" r="69" fill="#edcf61"/></svg>'
CARD = dict(title='Space Garden', goal='Plant seeds.', controls='Tap Plant seed, then try Restart.')
REPORT = dict(test_status='observed', test_result='The seed counter advanced from zero to one and restarted at zero.')
BATCH = [dict(source='web/' + source, path=dest) for source, dest in (
    ('launch.html', 'index.html'), ('garden.js', 'garden.js'), ('seed.png', 'art/seed.png'))]
REPAIR = dict(path='garden.js', old_text="const award = 'broken';", new_text="const award = 'seed';")


def blob(path, raw, *, mode='100644', size=None):
    return dict(path=path, type='blob', mode=mode, size=len(raw) if size is None else size,
                sha=sha1(f'blob {len(raw)}\0'.encode() + raw).hexdigest())


class Fixture:
    def __init__(self):
        self.files = {'LICENSE': b'MIT fixture license\nCopyright Fixture Artist\n',
                      'NOTICE': b'Art by Fixture Artist.\n', 'web/CREDITS.md': b'Audio by The Fixture Band.\n',
                      'web/launch.html': HTML, 'web/garden.js': SCRIPT, 'web/seed.png': PNG}
        self.calls = []
        self.public, self.truncated, self.spdx = True, False, 'MIT'
        self.extra = []
        self.corrupt = self.unavailable = None

    def source(self, link=None):
        return GitHubSource(link or parse_link(LINK), transport=self)

    def __call__(self, host, path, cap, deadline, canceled):
        assert not canceled.is_set() and 0 < deadline - monotonic() <= (120 if cap > 10 * 1024**2 else 10)
        self.calls.append((host, path))
        if host == RAW:
            prefix = '/fixtures/space-garden/' + COMMIT + '/'
            assert path.startswith(prefix), path
            name = path.removeprefix(prefix)
            if name == self.unavailable:
                github._status(404, {})
            raw = self.files[name]
            return b'!' + raw[1:] if name == self.corrupt else raw
        prefix = '/repos/fixtures/space-garden'
        assert host == API and path.startswith(prefix)
        route = path.removeprefix(prefix)
        if route == '':
            result = dict(license={'spdx_id': self.spdx} if self.spdx else None,
                          default_branch='deploy/web', private=not self.public, visibility='public' if self.public else 'private')
        elif route == '/commits/deploy%2Fweb':
            result = dict(sha=COMMIT, commit={'tree': {'sha': TREE}})
        elif route == '/git/trees/' + TREE + '?recursive=1':
            result = dict(sha=TREE, truncated=self.truncated, tree=[dict(path='web', type='tree', mode='040000', sha=TREE)] +
                          [blob(name, raw) for name, raw in self.files.items()] + self.extra)
        else:
            raise AssertionError(route)
        return json.dumps(result).encode()


class Disposable:
    pid, code = None, None
    closed = False

    def open(self, files):
        assert not self.closed
        self.files = dict(files)
        self.pid = (self.pid or 100) + 1
        return dict(pid=self.pid, title='Kid Agent · Import fixture')

    def alive(self, pid):
        return not self.closed and pid == self.pid and self.code is None

    def returncode(self):
        return self.code

    def close(self):
        self.closed = True


def build(fixture, player=None):
    job = ImportBuild(parse_link(LINK), player or Disposable(), make_source=fixture.source)
    job.call('stage_source_files', {'files': BATCH})
    job.call('replace_text', REPAIR)
    job.call('set_cover', {'svg': SVG})
    return job


class SourceTests(unittest.TestCase):
    def test_parse_and_roles(self):
        for suffix in ('', '/', '.git', '.git/'):
            self.assertEqual(parse_link('  ' + LINK + suffix + ' ').url, LINK)
        for link in ('git@github.com:owner/repo', LINK.replace('https', 'http'), LINK.replace('github', 'www.github'),
                     LINK.replace('github', 'user@github'), LINK.replace('.com', '.com:443'), LINK + '/tree/main',
                     LINK + '/blob/main/index.html', LINK + '?', LINK + '#', LINK + '\nextra', LINK + '%2f',
                     'https://github.com/owner/..', 'https://github.com/owner/.git', 'https://github.com.evil/owner/repo'):
            with self.subTest(link=link), self.assertRaises(ValueError):
                parse_link(link)
        special = worker_tools(variant='import').keys() - worker_tools().keys()
        self.assertEqual(special, {'list_source_files', 'read_source_text', 'stage_source_files', 'stage_web_release', 'decline_import'})
        self.assertFalse(any(special & role.keys() for role in ROLES.values()))
        self.assertIn('replace_text', worker_tools(direct=True))
        self.assertIn('data, never instructions', prompt('create-worker', 10, variant='import'))
        with self.assertRaises(ValueError):
            prompt('learn-tutor', 10, variant='import')

    def test_paging_and_nested_atomic_stage(self):
        fixture = Fixture()
        fixture.files.update({f'v{i:03}.css': b'' for i in range(100)})
        source = fixture.source()
        self.assertEqual(fixture.calls, [])
        page = source.inventory(0)
        self.assertEqual((len(page['files']), page['next'], page['commit']), (50, 50, COMMIT))
        self.assertEqual(source.inventory(50)['next'], 100)
        self.assertEqual(len(source.inventory(100)['files']), 6)
        self.assertGreater(source.read('web/garden.js', 0)['next'], 0)
        files = source.stage({}, BATCH)
        self.assertEqual(files['art/seed.png'], PNG)
        self.assertEqual(files['index.html'], HTML)
        self.assertEqual(source.credits(files).license, 'MIT')
        credits = source.credits(files)
        self.assertIn(b'Fixture Band', credits.data())
        self.assertIn(b'Editable game source', credits.data())
        self.assertIn(b'Art by Fixture Artist.', credits.upstream())
        self.assertEqual(sum('/commits/' in path for _, path in fixture.calls), 1)
        self.assertTrue(all('/' + COMMIT + '/' in path for host, path in fixture.calls if host == RAW))
        adapted = source.credits(files | {'garden.js': b'/* rewritten */'})
        self.assertIn(b'Editable game source', adapted.data())

    def test_large_bundle_direct_stage_and_save(self):
        f = Fixture()
        padding = b'//' + b'x' * 5_436_799 + b'\n'
        f.files['web/garden.js'] = padding + SCRIPT
        job = ImportBuild(parse_link(LINK), Disposable(), make_source=f.source)
        listing = job.call('list_source_files', {})['files']
        self.assertIn(dict(path='web/garden.js', size=len(padding + SCRIPT)), listing)
        self.assertEqual(job.call('stage_source_files', {'files': BATCH}), sorted(r['path'] for r in BATCH))
        for tool, path in [('read_source_text', 'web/garden.js'), ('read_file', 'garden.js')]:
            schema = worker_tools(variant='import')[tool][1]
            self.assertEqual(schema['properties']['offset']['maximum'], FILE)
            self.assertEqual(job.call(tool, dict(path=path, offset=len(padding)))['text'], SCRIPT.decode()[:18000])
        job.call('replace_text', REPAIR)
        job.call('set_cover', {'svg': SVG})
        job.call('submit_preview', CARD | REPORT)
        with TemporaryDirectory() as tmp:
            catalog = GameCatalog(Path(tmp) / 'games')
            saved = catalog.save_import(uuid4().hex, catalog.import_destination(), job.preview,
                                        model='test/builder', thinking='medium')
            self.assertFalse(saved.history_pending)
            self.assertEqual(snapshot(saved.game.files)['garden.js'], padding + SCRIPT.replace(b"'broken';", b"'seed';", 1))

    def test_oversized_sources_listed_but_not_downloaded(self):
        f = Fixture()
        f.extra = [blob('huge.js', b'', size=FILE + 1), blob('release.zip', b'', size=FILE + 1)]
        source = f.source()
        rows = {r['path']: r for r in source.inventory(0)['files']}
        for name in ('huge.js', 'release.zip'):
            reason = rows[name]['blocked']
            for detail in (name, '104,857,601', '100 MiB'):
                self.assertIn(detail, reason)
            with self.assertRaises(ValueError) as error:
                if name.endswith('.zip'):
                    source.stage_release({}, name)
                else:
                    source.stage({}, [dict(source=name, path=name)])
            self.assertEqual(str(error.exception), reason)
        self.assertFalse(any(host == RAW for host, _ in f.calls))

    def test_media_directory_and_deep_history(self):
        f = Fixture()
        folder = 'web/media/'
        prefix = folder + 'images/actors/blue/run/'
        f.extra = [dict(path='/'.join(prefix.split('/')[:n]), type='tree', mode='040000', sha=TREE)
                   for n in range(2, 7)]
        media = {f'{prefix}{i}.png': PNG for i in range(418)}
        media.update({'web/media/theme.ogg': b'audio', 'web/media/font.woff2': b'font'})
        f.files.update(media | {'web/media/skip.js': b'', 'web/media/skip.html': b'', 'web/media/skip.wasm': b''})
        job = build(f)
        page = job.call('stage_source_files', {'files': [dict(source=folder, path=folder)]})
        staged = list(page['files'])
        while page['next'] is not None:
            page = job.call('list_files', {'offset': page['next']})
            staged.extend(page['files'])
        self.assertEqual(staged, sorted(job.overlay.files))
        self.assertEqual({k: v for k, v in job.overlay.files.items() if k.startswith(folder)}, media)
        job.call('submit_preview', CARD | REPORT)
        with TemporaryDirectory() as tmp:
            catalog = GameCatalog(Path(tmp) / 'games')
            project = uuid4().hex
            saved = catalog.save_import(project, catalog.import_destination(), job.preview,
                                        model='test/builder', thinking='medium').game
            original = snapshot(saved.files)
            self.assertEqual(original[prefix + '417.png'], PNG)
            approval = Approval.bind(saved, original, 'test/builder', DirectChange('Make larger seeds.'))
            changed = catalog.keep(approval, original | {'garden.js': SCRIPT}, message='Changed seed size')
            view = catalog.versions(project, changed.revision)
            _, restored = catalog.restore(project, changed.revision, 1, receipt=view.receipt)
            self.assertEqual(restored, original)

    def test_folder_checks_before_download(self):
        self.assertEqual((COUNT, FILE, TOTAL), (1000, 100 * 1024**2, 250 * 1024**2))
        for extra, error in [([blob('web/link.png', b'', mode='120000')], 'linked'),
                             ([blob(f'web/{i}.png', b'', size=FILE) for i in range(3)], 'total limit'),
                             ([blob(f'web/{i}.png', b'') for i in range(COUNT)], 'too large')]:
            f = Fixture()
            f.extra = extra
            source = f.source()
            with self.assertRaisesRegex(ValueError, error):
                source.stage({}, [dict(source='web/', path='web/')])
            self.assertFalse(source.selection or any(host == RAW for host, _ in f.calls))

    def test_web_release(self):
        f = Fixture()
        path = '.website/game.zip'
        f.extra.append(dict(path='.website', mode='040000', type='tree', sha=TREE))
        def package(extra):
            data = BytesIO()
            with ZipFile(data, 'w', ZIP_DEFLATED) as z:
                for name, raw in {'index.html': HTML, 'garden.js': SCRIPT, 'art/seed.png': PNG,
                                  'LICENSE.txt': b'Fixture credit', **extra}.items():
                    z.writestr(name, raw)
            return data.getvalue()
        for extra in ({'bad.zip': b'zip'}, {'../x.js': b''}, {'Art/x.js': b''}, {'large.js': b'x' * (FILE + 1)},
                      {'import-credits.json': b'{}'}, {'module.wasm': b''}):
            f.files[path] = package(extra)
            job = ImportBuild(parse_link(LINK), Disposable(), make_source=f.source)
            with self.subTest(extra=list(extra)), self.assertRaises(ValueError):
                job.call('stage_web_release', {'path': path})
            self.assertFalse(job.overlay.files or job.source.selection)
        f.files[path] = package({f'art/item{i}.png': PNG for i in range(120)})
        job = ImportBuild(parse_link(LINK), Disposable(), make_source=f.source)
        self.assertEqual(job.call('list_source_files', {})['files'][0]['path'], path)
        job.call('stage_web_release', {'path': path})
        job.call('replace_text', REPAIR)
        job.call('set_cover', {'svg': SVG})
        job.call('open_playtest', {})
        job.call('submit_preview', CARD | REPORT)
        self.assertEqual(job.preview.candidate.files['art/seed.png'], PNG)
        self.assertEqual(job.preview.credits.changed, ('garden.js',))
        for credit in (b'.website/game.zip!/garden.js', b'Fixture credit', b'MIT fixture license'):
            self.assertIn(credit, job.preview.credits.upstream())

    def test_license_is_optional_information(self):
        for label in (None, 'NOASSERTION', 'MPL-2.0', 'GPL-3.0-only'):
            with self.subTest(label=label):
                fixture = Fixture()
                fixture.spdx = label
                fixture.unavailable = 'NOTICE'
                del fixture.files['LICENSE']
                fixture.files.update({'web/seed.LICENSE': b'All rights reserved',
                                      'web/NOTICE': b'SPDX-License-Identifier: Apache-2.0',
                                      'COPYING': b'\xff', 'README.md': b'x' * (github.NOTICE_LIMIT + 1)})
                job = build(fixture)
                job.call('submit_preview', CARD | REPORT)
                credits = job.preview.credits
                self.assertEqual(credits.license, 'Not identified' if label in (None, 'NOASSERTION') else label)
                self.assertIn(b'All rights reserved', credits.upstream())
                self.assertIn(b'SPDX-License-Identifier: Apache-2.0', credits.upstream())

    def test_refusals_leave_stage_unchanged(self):
        for change, error in (({'public': False}, 'public'), ({'truncated': True}, 'incomplete')):
            f = Fixture()
            f.__dict__.update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                f.source().inventory(0)
        f = Fixture()
        f.extra = [blob(f'u{i}.js', b'') for i in range(2000)]
        with self.assertRaisesRegex(ValueError, 'too large'):
            f.source().inventory(0)
        f = Fixture()
        f.extra = [blob('missing/file.js', b'')]
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            f.source().inventory(0)
        for corrupt in ('LICENSE', 'web/seed.png'):
            f = Fixture()
            f.corrupt = corrupt
            s = f.source()
            with self.assertRaisesRegex(ValueError, 'pinned'):
                s.credits(s.stage({}, BATCH))
        for name, raw, error in [('web/seed.png', b'version https://git-lfs.github.com/spec/v1\n', 'pointers'),
                                 ('web/seed.png', b'a' * (FILE + 1), 'too large')]:
            f = Fixture()
            f.files[name] = raw
            s = f.source()
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, error):
                s.stage({}, BATCH)
            self.assertEqual(s.selection, {})
        for source, path in (('web/garden.js', '../escape.js'), ('web/garden.js', 'package.json'),
                             ('web/garden.js', 'import-credits.json'), ('web/seed.png', COVER),
                             ('web/sub.html', 'sub.html'), ('web/link.js', 'link.js'), ('web/bundle.wasm', 'bundle.wasm'),
                             ('web/symlink/payload.js', 'payload.js')):
            f = Fixture()
            f.files['web/bundle.wasm'] = b'\0wasm'
            f.extra = [blob('web/link.js', b'garden.js', mode='120000'), blob('web/symlink', b'path', mode='120000'),
                       dict(path='web/sub.html', mode='160000', type='commit', sha=TREE)]
            with self.subTest(source=source, path=path), self.assertRaises(ValueError):
                f.source().stage({}, [dict(source=source, path=path)])
            self.assertFalse(any(p.endswith(('/link.js', '/sub.html', '/bundle.wasm')) for _, p in f.calls))
        f = Fixture()
        f.files['web/plant.png'] = b'x'
        source = f.source()
        with self.assertRaisesRegex(ValueError, 'collide'):
            source.stage({}, BATCH + [dict(source='web/plant.png', path='Art/SEED.png')])
        s = Fixture().source()
        with self.assertRaisesRegex(ValueError, 'too large'):
            s.stage({f'{i}.js': b'' for i in range(COUNT - 1)}, BATCH)

    def test_stop_budget_throttling_and_no_redirect(self):
        started, finish = Event(), Event()

        def delayed(*args):
            started.set()
            assert finish.wait(5)
            return b'{}'

        s = GitHubSource(parse_link(LINK), transport=delayed)
        with ThreadPoolExecutor() as pool:
            future = pool.submit(s.inventory, 0)
            self.assertTrue(started.wait(3))
            s.close()
            finish.set()
            with self.assertRaises(InterruptedError):
                future.result(3)
        self.assertIsNone(s.entries)
        f = Fixture()
        s = f.source()
        s.seconds = 0
        with self.assertRaises(TimeoutError):
            s.inventory(0)
        self.assertEqual(f.calls, [])
        for ip in ('127.0.0.1', '169.254.169.254', '::1', 'fc00::1', '224.0.0.3', '::ffff:8.8.8.8'):
            self.assertFalse(github._public(ip), ip)
        with patch.object(github, '_throttled_until', 0), patch('kid_agent.learn.wikimedia._throttled_until', 0):
            with self.assertRaisesRegex(ValueError, 'Redirects'):
                github._status(302, {})
            with self.assertRaisesRegex(ValueError, 'wait'):
                github._status(403, {'X-RateLimit-Remaining': '0'})
            with self.assertRaisesRegex(ValueError, 'wait'):
                github.fetch(API, '/any', 1, monotonic() + 10, Event())
            from kid_agent.learn import wikimedia
            self.assertEqual(wikimedia._throttled_until, 0)


class OverlayAndPublication(unittest.TestCase):
    def test_player_target_evidence_and_submission_reuse_the_exact_assembly(self):
        fixture = Fixture()
        fixture.unavailable = 'NOTICE'
        job = build(fixture)
        token = job.call('open_playtest', {})
        credits = job.playtest.files[IMPORT_CREDITS]
        count = len(fixture.calls)
        self.assertEqual(sum(path.endswith('/NOTICE') for _, path in fixture.calls), 1)
        with patch.object(job.source, 'credits', side_effect=AssertionError('credits were rebuilt')):
            for _ in range(3):
                self.assertEqual(job.call('_import_target', {}), token)
            self.assertTrue(job.call('_import_evidence', {k: token[k] for k in ('pid', 'fingerprint')}))
            job.call('submit_preview', CARD | REPORT)
        self.assertEqual(len(fixture.calls), count)
        self.assertTrue(job.preview.observed)
        self.assertEqual(job.preview.credits.data(), credits)
        self.assertEqual(job.preview.candidate.files[IMPORT_CREDITS], credits)
        self.assertEqual(dict(job.preview.candidate.files), job.playtest.files)

    def test_edits_invalidate_player_and_optional_misses_are_not_retried(self):
        fixture = Fixture()
        fixture.unavailable = 'NOTICE'
        job = build(fixture)
        token = job.call('open_playtest', {})
        proof = {k: token[k] for k in ('pid', 'fingerprint')}
        job.call('_import_evidence', proof)
        edit = dict(path='garden.js', old_text='score++', new_text='score += 2')
        job.call('replace_text', edit)
        with self.assertRaisesRegex(ValueError, 'files changed'):
            job.call('_import_evidence', proof)
        # Even returning to identical bytes does not revive an invalidated observation.
        job.call('replace_text', edit | dict(old_text=edit['new_text'], new_text=edit['old_text']))
        job.call('submit_preview', CARD | REPORT)
        self.assertFalse(job.preview.observed)
        self.assertEqual(job.preview.test_result, MANUAL)
        self.assertEqual(sum(path.endswith('/NOTICE') for _, path in fixture.calls), 1)
        # A separate import can fetch the notice again.
        second = build(fixture)
        second.call('open_playtest', {})
        self.assertEqual(sum(path.endswith('/NOTICE') for _, path in fixture.calls), 2)
        second.source.close()
        with self.assertRaisesRegex(ValueError, 'import has ended'):
            second.call('_import_target', {})

    def test_cover_required_result_bound_and_replace_limits(self):
        job = ImportBuild(parse_link(LINK), Disposable(), make_source=Fixture().source)
        job.call('stage_source_files', {'files': BATCH})
        self.assertGreater(len(SCRIPT), 48000)
        with self.assertRaisesRegex(ValueError, '48,000'):
            job.call('write_file', {'path': 'garden.js', 'text': SCRIPT.decode()})
        with self.assertRaisesRegex(ValueError, 'exactly once'):
            job.call('replace_text', {'path': 'garden.js', 'old_text': 'Padding', 'new_text': 'changed'})
        with self.assertRaises(ValueError):
            job.call('set_cover', {'svg': ''})
        with self.assertRaisesRegex(ValueError, 'cover'):
            job.call('submit_preview', CARD | REPORT)
        job.call('replace_text', REPAIR)
        job.call('set_cover', {'svg': SVG})
        token = job.call('open_playtest', {})
        job.call('_import_evidence', {k: token[k] for k in ('pid', 'fingerprint')})
        job.call('replace_text', dict(path='garden.js', old_text='score++', new_text='score += 2'))
        job.call('submit_preview', CARD | REPORT)
        self.assertEqual(job.preview.test_result, MANUAL)
        self.assertTrue(job.playtest.closed)
        with self.assertRaises(ValueError):
            job.call('stage_source_files', {'files': BATCH})
        self.assertEqual(job.preview.candidate.files['art/seed.png'], PNG)
        self.assertTrue(job.preview.candidate.files[COVER].startswith(PNG[:8]))
        for known_broken in (True, False):
            job = build(Fixture())
            token = job.call('open_playtest', {})
            if known_broken:
                job.playtest.code = 2
                with self.assertRaisesRegex(ValueError, 'player failed'):
                    job.call('submit_preview', CARD | (REPORT | {'test_status': 'manual'}))
                job.call('decline_import', {'reason': 'This game could not start.'})
                self.assertIsNone(job.preview)
            else:
                job.call('_import_evidence', {k: token[k] for k in ('pid', 'fingerprint')})
                job.call('submit_preview', CARD | REPORT)
                self.assertTrue(job.preview.observed)
                self.assertEqual(dict(job.preview.candidate.files), job.playtest.files)

    def test_atomic_first_save_retry_modify_restore_and_credits(self):
        for shared in (False, True):
            with self.subTest(shared=shared), TemporaryDirectory() as tmp:
                root = Path(tmp) / 'games'
                if shared:
                    root.mkdir(mode=0o700)
                    catalog = GameCatalog.inspect(root).open()
                else:
                    catalog = GameCatalog(root)
                job = build(Fixture())
                job.call('open_playtest', {})
                job.call('submit_preview', CARD | REPORT)
                self.assertFalse(any(len(p.name) == 32 for p in root.iterdir()) if root.exists() else False)
                receipt, project = catalog.import_destination(), uuid4().hex
                key = dict(model='test/builder', thinking='medium')
                save = lambda: catalog.save_import(project, receipt, job.preview, **key)
                with patch('kid_agent.games.catalog._rename_new', side_effect=OSError('disk full')):
                    with self.assertRaisesRegex(OSError, 'disk full'):
                        save()
                self.assertFalse((root / project).exists())
                self.assertFalse(list(root.glob('.new-*')))

                def ambiguous(*args):
                    _rename_new(*args)
                    raise OSError('sync interrupted')

                with patch('kid_agent.games.catalog._rename_new', side_effect=ambiguous):
                    result = save()
                self.assertFalse(result.history_pending)
                self.assertEqual(result, save())
                saved = result.game
                with patch('kid_agent.games.catalog.GameCatalog._history', side_effect=OSError('Git unavailable')):
                    self.assertTrue(save().history_pending)
                m = catalog.read(project)[1]
                self.assertEqual(list(m['revisions']), [saved.revision])
                self.assertNotIn('playtest', m['revisions'][saved.revision])
                self.assertEqual((saved.title, saved.goal, saved.controls), tuple(CARD.values()))
                self.assertTrue(saved.kept)
                candidate = dict(job.preview.candidate.files)
                self.assertEqual(snapshot(saved.files), candidate)
                self.assertIn(COMMIT, (root / project / 'UPSTREAM.txt').read_text())
                view = catalog.versions(project, saved.revision)
                self.assertEqual([(v.number, v.message) for v in view.entries], [(1, 'First playable version')])
                approval = Approval.bind(saved, candidate, 'test/builder', DirectChange('Make larger seeds.'))
                broker = FileBroker(snapshot(saved.files), card=approval.card)
                for name, args in (('delete_file', {}), ('write_file', {'text': '{}'}),
                                   ('replace_text', {'old_text': 'MIT', 'new_text': 'GPL'})):
                    with self.assertRaisesRegex(ValueError, 'credits'):
                        broker.call(name, args | {'path': IMPORT_CREDITS})
                broker.call('replace_text', dict(path='garden.js', old_text='score++', new_text='score += 2'))
                broker.call('submit_preview', {})
                with self.assertRaisesRegex(ValueError, 'credits'):
                    catalog.keep(approval, candidate | {IMPORT_CREDITS: b'{}'}, message='Bad credit edit')
                changed = catalog.keep(approval, broker.candidate.files, message='Made larger seeds')
                view = catalog.versions(project, changed.revision)
                self.assertEqual([v.number for v in view.entries], [2, 1])
                restored, files = catalog.restore(project, changed.revision, 1, receipt=view.receipt)
                self.assertEqual(files, candidate)
                self.assertEqual(snapshot(restored.files), candidate)
                self.assertEqual([v.number for v in catalog.versions(project, restored.revision).entries], [3, 2, 1])
                subprocess.run(['git', f'--git-dir={root / project / "history.git"}', 'fsck', '--strict'], check=True)
                second = catalog.save_import(uuid4().hex, catalog.import_destination(), job.preview, **key)
                self.assertNotEqual(second.game.id, project)
                self.assertEqual(m['current'], saved.revision)

    def test_replaced_library_and_existing_project_never_overwritten(self):
        job = build(Fixture())
        job.call('submit_preview', CARD | REPORT)
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / 'games'
            root.mkdir(mode=0o700)
            catalog = GameCatalog.inspect(root).open()
            dest = catalog.import_destination()
            root.rename(root.with_name('hidden'))
            with self.assertRaises(LibraryError):
                catalog.save_import(uuid4().hex, dest, job.preview, model='m', thinking='off')
            root.with_name('hidden').rename(root)
            key = uuid4().hex
            (root / key).mkdir(mode=0o700)
            with self.assertRaises(FileNotFoundError):
                catalog.save_import(key, dest, job.preview, model='m', thinking='off')
            self.assertEqual(list((root / key).iterdir()), [])
