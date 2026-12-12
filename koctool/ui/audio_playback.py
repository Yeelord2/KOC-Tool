"""Coordinate audible playback across editor previews and media windows."""
import threading
import weakref

playback_lock = threading.RLock()
_active = None


def claim_playback(owner):
    """Stop the previous owner before starting this one; callers hold the lock."""
    global _active
    with playback_lock:
        previous = _active() if _active else None
        if previous is not None and previous is not owner:
            previous.stop()
        _active = weakref.ref(owner)


def release_playback(owner):
    global _active
    with playback_lock:
        if _active and _active() is owner:
            _active = None
