"""One pinned, offline resource; not a general dependency resolver."""
from hashlib import sha256
import posixpath
from urllib.parse import unquote, urlsplit

from ..paths import RESOURCES, encode

PREFIX = 'vendor/three-r187/'
MODULE = PREFIX + 'three.module.js'
CORE = PREFIX + 'three.core.js'
CREDITS = PREFIX + 'credits.json'
BUNDLE = RESOURCES / PREFIX
REVISION = '7e89746a687bb88271253698fa108b1dd59825d0'
HASHES = {
    'three.module.js': (658900, '104f56145899722094556490d787aae0617cc2fc3382f31df02d724ea1aee341'),
    'three.core.js': (1474799, '613e370f76638fdef83926642bf256dc9615684922de1ce1f63a8583e5d78578'),
    'LICENSE': (1081, '8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc'),
    'UPSTREAM.txt': (626, '5a8e94072fb3bb20e7889ebbd79b3f16473752548c1321a33a397d5865491cc6'),
}


def bundled_files():
    verified = {}
    for name, (size, digest) in HASHES.items():
        try:
            with (BUNDLE / name).open('rb') as stream:
                raw = stream.read(size + 1)
        except OSError as exc:
            raise ValueError(f'The offline Three.js bundle is missing or unreadable ({name}).') from exc
        if len(raw) != size or sha256(raw).hexdigest() != digest:
            raise ValueError(f'The offline Three.js bundle did not pass verification ({name}).')
        verified[name] = raw
    return {MODULE: verified['three.module.js'], CORE: verified['three.core.js'], CREDITS: encode({
        'name': 'Three.js r187 (0.187.0)', 'license': 'MIT', 'license_text': verified['LICENSE'].decode(),
        'upstream': 'https://github.com/mrdoob/three.js', 'revision': REVISION,
        'sha256': {name: HASHES[name][1] for name in ('three.module.js', 'three.core.js')},
    })}


def _matches(path, reference):
    if not reference.startswith(('./', '../')):
        return False
    url = urlsplit(reference)
    return (not (url.scheme or url.netloc or url.query or url.fragment)
            and posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(url.path))) == MODULE)


def requested(files, imports):
    return any(_matches(name, ref) for name, raw in files.items()
               if name.endswith(('.js', '.mjs')) and name not in (MODULE, CORE)
               for kind, ref in imports(raw.decode()) if kind == 'import')


def attach(files, owned, imports):
    if owned and MODULE in files:
        return files  # A self-contained base owns its files, not the app.
    if not requested(files, imports):
        return files
    bundle = bundled_files()
    for path, raw in bundle.items():
        if ((path in files and files[path] != raw) or any(
                other.startswith(path + '/') or path.startswith(other + '/') for other in files)):
            raise ValueError(f'The offline Three.js bundle conflicts with a game file at {path}. Nothing was replaced.')
    return bundle | files
