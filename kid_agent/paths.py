"""Private XDG paths and small, durable, atomic metadata files."""
from ctypes import CDLL, get_errno
import json
import os
from pathlib import Path
import tempfile
from uuid import uuid4

RESOURCES = Path(__file__).parent / "resources"
APP_ID = "com.mcglaw.KidAgent"
MANIFEST_LIMIT = 65_536


def xdg(name, fallback):
    value = os.environ.get(f"XDG_{name}_HOME", "")
    return Path(value) if os.path.isabs(value) else Path.home() / fallback


def config():
    return xdg("CONFIG", ".config") / "kid-agent"


def data():
    return xdg("DATA", ".local/share") / "kid-agent"


def games_folder(path):
    """Writable directory in a trusted shared library; never follow a linked path."""
    if path != path.resolve(strict=True) or not path.is_dir():
        raise ValueError(f'The games folder was moved or replaced: {path}')
    if not os.access(path, os.R_OK | os.W_OK | os.X_OK) or os.statvfs(path).f_flag & os.ST_RDONLY:
        raise PermissionError(f'Read, write and search access is required: {path}')
    return path


def existing_private_dir(path):
    from stat import S_ISDIR
    st = path.lstat()
    if (not S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077
            or path.absolute() != path.resolve(strict=True)):
        raise ValueError(f"Not a private directory: {path}")
    return path


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    st = path.lstat()
    if path.is_symlink() or not path.is_dir() or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError(f"Not a private directory: {path}")
    return path


def run_dir(prefix):
    root = os.environ.get("XDG_RUNTIME_DIR")
    parent = Path(root) if root and os.path.isabs(root) and len(os.fsencode(root)) < 62 else Path('/tmp')
    return tempfile.TemporaryDirectory(prefix=f"ka-{prefix}-", dir=parent)


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(path, content, mode=0o600):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        sync_dir(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def rename_new(source_fd, source, dest_fd, dest):
    """Linux atomic publication; never replace even an empty directory."""
    rename = CDLL(None, use_errno=True).renameat2
    if rename(source_fd, os.fsencode(source), dest_fd, os.fsencode(dest), 1) != 0:  # RENAME_NOREPLACE
        error = get_errno()
        raise OSError(error, os.strerror(error), dest)


def rename_path_new(source, dest):
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    source_fd = os.open(source.parent, flags)
    try:
        dest_fd = os.open(dest.parent, flags)
        try:
            rename_new(source_fd, source.name, dest_fd, dest.name)
        finally:
            os.close(dest_fd)
    finally:
        os.close(source_fd)


def same_entry(path, owned):
    try:
        return owned is not None and os.path.samestat(path.lstat(), owned)
    except FileNotFoundError:
        return False


def atomic_new(directory_fd, name, content):
    temporary = f'.write-{uuid4().hex[:8]}'
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600, dir_fd=directory_fd)
    owned = None
    try:
        with os.fdopen(fd, 'wb') as stream:
            owned = os.fstat(stream.fileno())
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        rename_new(directory_fd, temporary, directory_fd, name)
        os.fsync(directory_fd)
    finally:
        try:
            if owned is not None and os.path.samestat(owned, os.stat(temporary, dir_fd=directory_fd, follow_symlinks=False)):
                os.unlink(temporary, dir_fd=directory_fd)
        except FileNotFoundError:
            pass


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Metadata contains duplicate fields.')
    return result


def manifest(path, limit=MANIFEST_LIMIT, *, owned=False):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, 'rb') as f:
        import stat
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or owned and st.st_uid != os.getuid():
            raise ValueError(f'Metadata must be an owned regular file: {path}' if owned else
                             'Manifest must be a regular file.')
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Manifest exceeds its size limit.')
    try:
        value = json.loads(raw, object_pairs_hook=unique_fields)
    except RecursionError as exc:
        raise ValueError(f'Metadata is nested too deeply: {path.name}') from exc
    if not isinstance(value, dict) or type(value.get('schema')) is not int or value['schema'] != 1:
        raise ValueError(f"Unsupported manifest version: {path.name}")
    return value
