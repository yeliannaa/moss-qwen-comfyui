"""Windows filesystem lease shared by the launcher and its child service."""
import ctypes
import os
from pathlib import Path
import re
import stat
import uuid

RESOURCE_ROOT = Path(__file__).resolve().parent / 'lock-root'


class ResourceLockError(RuntimeError):
    pass


def require(condition, code):
    if not condition:
        raise ResourceLockError(code)


def is_reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def checked_path(value, *, directory=False, new=False, max_bytes=None):
    """Walk every ancestor, including Windows junctions; never follow a link."""
    path = Path(value)
    require(path.is_absolute(), "MOSS_PATH_INVALID")
    require(not any(part in ("..", ".") for part in path.parts), "MOSS_PATH_INVALID")
    path = Path(os.path.abspath(path))
    for parent in reversed(path.parents):
        try:
            info = parent.lstat()
        except OSError:
            raise ResourceLockError("MOSS_PATH_INVALID") from None
        require(stat.S_ISDIR(info.st_mode) and not is_reparse(info), "MOSS_PATH_UNTRUSTED")
    if new:
        require(not os.path.lexists(path), "MOSS_OUTPUT_EXISTS")
        return path
    try:
        info = path.lstat()
    except OSError:
        raise ResourceLockError("MOSS_PATH_INVALID") from None
    require(not is_reparse(info), "MOSS_PATH_UNTRUSTED")
    if directory:
        require(stat.S_ISDIR(info.st_mode), "MOSS_PATH_INVALID")
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "MOSS_PATH_UNTRUSTED")
        if max_bytes is not None:
            require(0 < info.st_size <= max_bytes, "MOSS_FILE_SIZE_INVALID")
    return path


def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def read_exclusive_file(path, max_bytes):
    checked_path(path, max_bytes=max_bytes)
    before = path.lstat()
    with path.open("rb") as source:
        opened = os.fstat(source.fileno())
        require(identity(opened) == identity(before) and opened.st_nlink == 1, "MOSS_FILE_CHANGED")
        data = source.read(max_bytes + 1)
        require(identity(os.fstat(source.fileno())) == identity(opened), "MOSS_FILE_CHANGED")
    require(len(data) <= max_bytes and identity(path.lstat()) == identity(before), "MOSS_FILE_CHANGED")
    return data


class ResourceLease:
    """GUI owns the lock until child closure; direct CLI acquires its own lock."""
    def __init__(self, inherited=None):
        self.path = RESOURCE_ROOT / '.moss-image.lock'
        self.inherited = inherited
        self.fd = None
        self.token = (inherited or f'{os.getpid()} moss-comfyui {uuid.uuid4().hex}').encode('ascii')

    def assert_owned(self):
        path = checked_path(self.path, max_bytes=256)
        require(read_exclusive_file(path, 256) == self.token, "MOSS_LOCK_CHANGED")
        if hasattr(self, 'file_id'):
            require((path.stat().st_dev, path.stat().st_ino) == self.file_id, "MOSS_LOCK_CHANGED")

    def __enter__(self):
        class MemoryStatus(ctypes.Structure):
            _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [(name, ctypes.c_ulonglong) for name in ('total', 'available', 'pageTotal', 'pageAvailable', 'virtualTotal', 'virtualAvailable', 'extended')]
        status = MemoryStatus(); status.length = ctypes.sizeof(status)
        require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status.available >= 8 * 1024 ** 3, "MOSS_MEMORY_LOW")
        checked_path(RESOURCE_ROOT, directory=True)
        if self.inherited is not None:
            require(re.fullmatch(str(os.getppid()) + r' local-pose [a-f0-9]{32}', self.inherited), "MOSS_LOCK_CHANGED")
            info = checked_path(self.path, max_bytes=256).stat()
            self.file_id = (info.st_dev, info.st_ino)
        if self.inherited is None:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0), 0o600)
            except FileExistsError:
                raise ResourceLockError("MOSS_RESOURCE_BUSY") from None
            info = os.fstat(self.fd); self.file_id = (info.st_dev, info.st_ino)
            os.write(self.fd, self.token); os.fsync(self.fd)
        try:
            self.assert_owned()
        except Exception:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        if self.fd is not None:
            try:
                self.assert_owned()
                os.close(self.fd); self.fd = None
                self.assert_owned()
                info = self.path.stat()
                if (info.st_dev, info.st_ino) == self.file_id:
                    self.path.unlink()
            except (OSError, ResourceLockError):
                pass
            finally:
                if self.fd is not None:
                    os.close(self.fd); self.fd = None
