"""Run blocking work on a thread pool; deliver progress and results on the UI thread."""
from concurrent.futures import CancelledError
import threading
import traceback

from PyQt6.QtCore import QCoreApplication, QObject, QRunnable, QThreadPool, pyqtSignal

# Each task's work function, context and outcome, kept by the UI thread until the task completes there: the pool thread
# drops its own references before it signals the end, so nothing of a task is freed on a pool thread.
_LIVE = {}
_CONTEXTS = set()           # contexts of tasks that have not finished (cancelled at shutdown)


class TaskContext:
    """Passed to every work function: progress reporting and cooperative cancellation."""

    def __init__(self, signals):
        self._signals = signals
        self.cancelled = threading.Event()

    def progress(self, message, percent=None):
        self.check()
        self._signals.progress.emit(str(message), -1.0 if percent is None else float(percent))

    def check(self):
        if self.cancelled.is_set():
            raise CancelledError()


class _Signals(QObject):
    progress = pyqtSignal(str, float)
    ended = pyqtSignal()                    # (the outcome is in the task's list, taken on the UI thread)


class _Runnable(QRunnable):
    """The pool deletes it on its own thread once run returns, so it holds nothing of the task by then: the task's
    objects are freed on the UI thread. (A task's signals object used to die with it there — a QObject of the UI
    thread deleted from a pool thread, the Python slots the UI thread was calling freed with it: the user's KOC Porter
    crashes, 2026-10-23, an access violation entering a freed closure; 27 of 33 tasks in a Manage Part session were
    freed on a pool thread.)"""

    def __init__(self, task):
        super().__init__()
        self.task = task                    # (work, signals, context, outcome)
        self.setAutoDelete(True)

    def run(self):
        work, signals, context, outcome = self.task
        self.task = None
        try:
            outcome.append((True, work(context)))
        except BaseException as exc:  # delivered to the UI thread, never swallowed
            exc.__koc_traceback__ = traceback.format_exc()
            outcome.append((False, exc))
        _CONTEXTS.discard(context)
        del work, context, outcome
        signals.ended.emit()


class TaskHandle:
    def __init__(self, signals, context):
        self.signals, self.context = signals, context
        self.finished = False

    def cancel(self):
        self.context.cancelled.set()

    @property
    def cancelled(self):
        return self.context.cancelled.is_set()


_POOL = None


def pool():
    global _POOL
    if _POOL is None:
        _POOL = QThreadPool()
        _POOL.setMaxThreadCount(max(2, min(6, QThreadPool.globalInstance().maxThreadCount())))
    return _POOL


def run_task(work, *, done=None, failed=None, progress=None, finished=None):
    """Start ``work(context)`` in the pool. Callbacks run on the UI thread.

    ``failed`` receives the exception; cancellation arrives as ``CancelledError``.
    ``finished`` always runs last, after ``done`` or ``failed``.
    """
    # (owned by the application and deleted on the UI thread when the task completes: never by Python reference
    # counting, which could happen on the pool thread)
    signals = _Signals(QCoreApplication.instance())
    context = TaskContext(signals)
    handle = TaskHandle(signals, context)
    outcome = []
    _LIVE[signals] = (work, context, outcome)

    def complete():
        handle.finished = True
        _LIVE.pop(signals, None)
        signals.deleteLater()
        if finished:
            finished()

    def on_ended():
        ok, value = outcome.pop()
        if ok:
            on_done(value)
        else:
            on_failed(value)

    def on_done(result):
        try:
            if done and not context.cancelled.is_set():
                done(result)
            elif context.cancelled.is_set() and failed:
                failed(CancelledError())
        finally:
            complete()

    def on_failed(error):
        try:
            if failed:
                failed(error)
            elif not isinstance(error, CancelledError):
                import sys
                sys.stderr.write(getattr(error, '__koc_traceback__', repr(error)))
        finally:
            complete()

    signals.ended.connect(on_ended)
    if progress:
        signals.progress.connect(progress)
    _CONTEXTS.add(context)
    pool().start(_Runnable((work, signals, context, outcome)))
    return handle


_COLLECTOR = None


def collect_on_ui_thread(interval_ms=250):
    """Python's cycle collector run on the UI thread only, from a timer, instead of on whichever thread allocates.
    (It ran on the pool threads 3,647 times in one Manage Part session: a Qt object of the UI thread caught in a
    reference cycle was freed there with the Python slots the UI thread then called — the user's crashes, 2026-10-24,
    crash.log: "<lambda>" of widgets.py entered after it was freed, a task busy on another thread each time.)
    Collections follow Python's own thresholds; plain reference counting frees everything else as before."""
    global _COLLECTOR
    if _COLLECTOR is not None:
        return
    import gc
    from PyQt6.QtCore import QTimer
    first, second, third = gc.get_threshold()
    gc.disable()

    def collect():
        counts = gc.get_count()
        if counts[0] >= first:
            gc.collect(2 if counts[2] >= third else 1 if counts[1] >= second else 0)

    _COLLECTOR = QTimer(QCoreApplication.instance())
    _COLLECTOR.setInterval(interval_ms)
    _COLLECTOR.timeout.connect(collect)
    _COLLECTOR.start()


def wait_all(timeout_ms=30000):
    return pool().waitForDone(timeout_ms)


def shutdown(timeout_ms=5000):
    """At exit: cancel every running task and wait for the workers, so none outlives the interpreter (a
    worker still running while Python shuts down can crash the process)."""
    for context in list(_CONTEXTS):
        context.cancelled.set()
    if _POOL is not None:
        _POOL.clear()                       # tasks queued but not started
        _POOL.waitForDone(timeout_ms)
