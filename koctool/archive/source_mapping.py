"""Immutable archive snapshots backed by disposable disk storage, not private RAM.

Only large archive extents are copied, never the whole ISO. Each snapshot uses
an automatically deleted temporary file. Original files remain free to change
or be atomically replaced, exactly as with the former bytes-backed snapshots.
"""
import hashlib
import errno
import mmap
import os
import tempfile
import threading
import weakref

THRESHOLD = 64 * 1024 * 1024
_CACHE = weakref.WeakValueDictionary()
_LOCK = threading.RLock()


class ImmutableMapping(mmap.mmap):
    def __new__(cls, fd, length):
        return super().__new__(cls, fd, length, access=mmap.ACCESS_READ)

    def __init__(self, fd, length):
        pass


def immutable(data):
    return isinstance(data, bytes) or (isinstance(data, memoryview) and data.readonly
                                      and isinstance(data.obj, ImmutableMapping))


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _snapshot(path, offset, size, before):
    with open(path, 'rb') as source, tempfile.TemporaryFile() as backing:
        if offset + size > os.fstat(source.fileno()).st_size:
            raise ValueError('Source archive is truncated.')
        source.seek(offset); remaining = size; digest = hashlib.sha256()
        while remaining:
            chunk = source.read(min(remaining, 4 * 1024 * 1024))
            if not chunk: raise ValueError('Source archive is truncated.')
            backing.write(chunk); digest.update(chunk); remaining -= len(chunk)
        if _stamp(os.stat(path)) != before:
            raise ValueError('Source archive changed while reading.')
        backing.flush()
        mapped = ImmutableMapping(backing.fileno(), size)
        mapped.sha256 = digest.hexdigest()
    return mapped


def region(path, offset, size):
    """An owning read-only view, closed by Python after its last user releases it."""
    if offset < 0 or size < 0:
        raise ValueError('Invalid source archive extent.')
    if size < THRESHOLD or not size:
        with open(path, 'rb') as source:
            source.seek(offset); data = source.read(size)
        if len(data) != size: raise ValueError('Source archive is truncated.')
        return data
    before = _stamp(os.stat(path))
    key = (os.path.normcase(os.path.abspath(path)), offset, size, before)
    with _LOCK:
        existing = _CACHE.get(key)
        if existing is not None: return memoryview(existing)
        # TemporaryFile is unlinked immediately on Unix and delete-on-close on
        # Windows. mmap retains its backing storage until its last view is gone.
        try:
            mapped = _snapshot(path, offset, size, before)
        except OSError as exc:
            if exc.errno not in (errno.ENOSPC, getattr(errno, 'EDQUOT', -1)) and getattr(exc, 'winerror', None) != 112:
                raise
            # Keep the former behavior when the temporary volume is full.
            with open(path, 'rb') as source:
                source.seek(offset); data = source.read(size)
            if len(data) != size or _stamp(os.stat(path)) != before:
                raise ValueError('Source archive changed while reading.')
            return data
        _CACHE[key] = mapped
        return memoryview(mapped)


def fingerprint(data):
    if (isinstance(data, memoryview) and isinstance(data.obj, ImmutableMapping) and data.c_contiguous
            and data.ndim == 1 and data.itemsize == 1 and len(data) == len(data.obj)):
        return {'size': len(data), 'sha256': data.obj.sha256}
    buffer = bytes(data) if isinstance(data, memoryview) and not data.c_contiguous else data
    return {'size': len(data), 'sha256': hashlib.sha256(buffer).hexdigest()}
