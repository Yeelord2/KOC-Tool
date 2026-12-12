"""Nonblocking project locks held by Windows, with no lock files."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import hashlib
from pathlib import Path
from threading import Lock


_guard = Lock()
_active = set()
_BUSY = 'This project is being saved or opened by another operation.'


@contextmanager
def project_lock(path):
    identity = str(Path(path).resolve()).casefold()
    # Win32 mutexes are recursive on their owning thread. Reject same-thread
    # callbacks too, so a nested save cannot enter an unfinished transaction.
    with _guard:
        if identity in _active:
            raise ValueError(_BUSY)
        _active.add(identity)
    handle = None
    owned = False
    try:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
        kernel.ReleaseMutex.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle.restype = wintypes.BOOL
        name = 'Global\\KOCTool.Project.' + hashlib.sha256(identity.encode('utf-8')).hexdigest()
        handle = kernel.CreateMutexW(None, False, name)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        status = kernel.WaitForSingleObject(handle, 0)
        if status == 258:
            raise ValueError(_BUSY)
        if status not in (0, 128):
            raise ctypes.WinError(ctypes.get_last_error())
        # WAIT_ABANDONED also grants ownership. The caller recovers any
        # interrupted transaction before accessing the project's assets.
        owned = True
        yield
    finally:
        if handle:
            if owned:
                kernel.ReleaseMutex(handle)
            kernel.CloseHandle(handle)
        with _guard:
            _active.remove(identity)
