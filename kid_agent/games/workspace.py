"""A private Pi cwd, never a saved revision. Submit freezes a validated snapshot."""
import os
from pathlib import Path
from uuid import uuid4

from .files import DIR, IMPORT_CREDITS, TEXT, FileBroker, materialize, path_parts, snapshot


def protected(name):
    return Path(name).suffix not in TEXT or name.split('/')[0].casefold() == IMPORT_CREDITS


class GameWorkspace(FileBroker):
    def start(self, root):
        materialize(root, self.files, entry=False)
        self.root = root
        self.protected = {k: v for k, v in self.files.items() if protected(k)}
        return root

    def inspect(self):
        files = snapshot(self.root, entry=False)
        if {k: v for k, v in files.items() if protected(k)} != self.protected:
            raise ValueError('Protected game assets were changed outside the game tools.')
        return files

    def reader(self):
        """A turn-local read budget over this session's current private files."""
        broker = FileBroker({})

        def read(name, args):
            if name not in ('list_files', 'read_file'):
                raise ValueError('Planning cannot edit files.')
            broker.files = self.inspect()
            return broker.call(name, args)

        return read

    def call(self, name, args):
        before = self.inspect()
        self.files = dict(before)
        result = super().call(name, args)
        # Apply only the tool's own change; never rewrite the cwd underneath Pi.
        for path in before.keys() | self.files.keys():
            data = self.files.get(path)
            if before.get(path) != data:
                self._replace(path, data)
                if protected(path):  # Only set_cover can reach this path.
                    self.protected[path] = data
        return result

    def _replace(self, path, data):
        *parents, leaf = path_parts(path)
        fd = os.open(self.root, DIR)
        try:
            for part in parents:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(part, DIR, dir_fd=fd)
                os.close(fd)
                fd = child
            if data is None:
                os.unlink(leaf, dir_fd=fd)
                return
            tmp = '.stage-' + uuid4().hex
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd), 'wb') as stream:
                try:
                    stream.write(data)
                    stream.flush()
                    os.replace(tmp, leaf, src_dir_fd=fd, dst_dir_fd=fd)
                finally:
                    try:
                        os.unlink(tmp, dir_fd=fd)
                    except FileNotFoundError:
                        pass
        finally:
            os.close(fd)
