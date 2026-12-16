"""Read a small, flat-root web release in memory. Never extract to a filesystem."""
from io import BytesIO
from pathlib import PurePosixPath
import stat
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
from zlib import error as ZlibError

from . import cover
from .files import COUNT, FILE, IMPORT_CREDITS, MIB, TOTAL, path_parts, size_error, validate


def unpack(raw, check, notice_pattern, notice_limit):
    # ZipFile constructs all member objects before infolist() can check COUNT.
    # Bound the directory up front; these small releases need no ZIP64 footer.
    end = raw.rfind(b'PK\x05\x06', max(0, len(raw) - 65557))
    if (len(raw) > FILE or end < 0 or end + 22 > len(raw)
            or end >= 20 and raw[end-20:end-16] == b'PK\x06\x07'
            or int.from_bytes(raw[end+12:end+16], 'little') > MIB):
        raise ValueError('Invalid or oversized web release ZIP directory.')
    files, notices, names, seen = {}, {}, {}, set()
    total = notice_bytes = 0
    try:
        with ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            if len(members) > COUNT:
                raise ValueError('Too many ZIP members.')
            for item in members:
                check()
                directory = item.is_dir()
                path = item.filename.removesuffix('/')
                parts = path.split('/')
                kind = stat.S_IFMT(item.external_attr >> 16)
                if (item.orig_filename != item.filename or item.flag_bits & 1
                        or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                        or path in seen or directory and item.file_size):
                    raise ValueError('Unsupported or duplicate ZIP member.')
                seen.add(path)
                for i in range(1, len(parts) + 1):
                    prefix = '/'.join(parts[:i])
                    identity = (prefix, directory or i < len(parts))
                    if names.setdefault(prefix.casefold(), identity) != identity:
                        raise ValueError('ZIP member names collide.')
                # Credit text is recorded as metadata, never installed as a game asset.
                notice = not directory and notice_pattern.fullmatch(parts[-1]) and (
                    '.' not in parts[-1] or PurePosixPath(path).suffix.lower() in ('.md', '.txt'))
                if notice:
                    path_parts('/'.join(parts[:-1] + ['notice_text.txt']), directory=True)
                    if not all(c.isascii() and (c.isalnum() or c in '._-') for c in parts[-1]) or len(parts[-1]) > 80:
                        raise ValueError('Invalid ZIP notice name.')
                else:
                    path_parts(path, directory=directory)
                if path.casefold() in (cover.PATH, IMPORT_CREDITS) or PurePosixPath(path).suffix == '.wasm':
                    raise ValueError('Unsupported or reserved ZIP member.')
                total += item.file_size
                if item.file_size > FILE:
                    raise ValueError(size_error(path, item.file_size))
                if total > TOTAL:
                    raise ValueError('The unpacked release is too large.')
                if directory:
                    continue
                with archive.open(item) as stream:
                    # Never call unbounded read(): cap inflate output even if
                    # an archive understates its uncompressed size.
                    data = stream.read(item.file_size + 1)
                if len(data) != item.file_size or data.lstrip().startswith(b'version https://git-lfs.github.com/spec/'):
                    raise ValueError('Incomplete ZIP member.')
                if notice:
                    notice_bytes += len(data)
                    if notice_bytes > notice_limit:
                        raise ValueError('Too much release notice text.')
                    notices[path] = data.decode()
                else:
                    files[path] = data
    except (BadZipFile, ZlibError, EOFError, NotImplementedError) as exc:
        raise ValueError('Invalid or unsupported web release ZIP.') from exc
    if len(files) + 2 > COUNT:
        raise ValueError('No room for the cover and credits.')
    validate(files)
    check()
    return files, notices
