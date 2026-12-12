"""Run CPU work off the UI thread; deliver results only from Tk's event loop."""
from concurrent.futures import ThreadPoolExecutor


class BackgroundJobs:
    def __init__(self, widget):
        self.widget = widget
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='koctool-v3')
        self.pending = []
        self.timer = None
        self.closed = False
        self.destroy_binding = widget.bind('<Destroy>', self._destroy, add='+')

    def submit(self, work, success, failure):
        if self.closed:
            return
        future = self.executor.submit(work)
        self.pending.append((future, success, failure))
        if self.timer is None:
            self.timer = self.widget.after(30, self._poll)

    def _poll(self):
        self.timer = None
        waiting, completed = [], []
        for item in self.pending:
            (completed if item[0].done() else waiting).append(item)
        self.pending = waiting
        for future, success, failure in completed:
            if self.closed:
                return
            try:
                result = future.result()
                success(result)
            except Exception as exc:
                failure(exc)
        if self.pending and not self.closed:
            self.timer = self.widget.after(30, self._poll)

    def _destroy(self, event):
        if event.widget is self.widget:
            self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.widget.unbind('<Destroy>', self.destroy_binding)
        if self.timer is not None:
            self.widget.after_cancel(self.timer)
            self.timer = None
        for future, _, _ in self.pending:
            future.cancel()
        self.pending.clear()
        self.executor.shutdown(wait=False, cancel_futures=True)

