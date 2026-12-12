"""Thread-safe progress delivery for archive reads and indexing."""
from queue import SimpleQueue, Empty
from koctool.ui.progress import ProgressDialog


class ArchiveLoadingProgress:
    def __init__(self, parent, name, *, title='Loading Archive', message='Reading files…', on_progress=None):
        self.dialog = ProgressDialog(parent, title=title, message=f'{name}\n{message}', mode='indeterminate')
        self.on_progress = on_progress
        self.parent, self.name = parent, name
        self.queue = SimpleQueue()
        self.closed, self.determinate = False, False
        self.timer = parent.after(40, self._poll)
        self.binding = parent.bind('<Destroy>', self._destroyed, add='+')

    def report(self, message, percent):
        # Workers only touch the queue; every Tk call stays in the event loop.
        if not self.closed:self.queue.put((message, percent))

    def _poll(self):
        self.timer = None
        latest = None
        try:
            while True:
                latest = self.queue.get_nowait()
        except Empty:
            pass
        if latest and not self.closed:
            message, percent = latest
            if self.on_progress:self.on_progress(message)
            if not self.determinate:
                self.dialog.pb.stop()
                self.dialog.pb.configure(mode='determinate')
                self.determinate = True
            self.dialog.set_text(f'{self.name}\n{message}')
            self.dialog.set_progress(percent)
        if not self.closed:
            self.timer = self.parent.after(40, self._poll)

    def _destroyed(self, event):
        if event.widget is self.parent:
            self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.timer is not None:
            self.parent.after_cancel(self.timer)
            self.timer = None
        self.parent.unbind('<Destroy>', self.binding)
        self.dialog.close()


class EditorLoading:
    """Shared lifetime for editor indexing and model preparation dialogs."""

    def _start_loading_progress(self, name, *, title='Loading Parts', message='Reading files…'):
        self._finish_loading_progress()
        self.loading_progress=ArchiveLoadingProgress(self.window,name,title=title,
            message=message)
        return self.loading_progress

    def _start_frame_loading_progress(self):
        loading=getattr(self,'loading_progress',None)
        if loading is not None and not loading.closed:
            loading.report('Preparing selected part preview…',98)
            return
        self._finish_loading_progress()
        # Item changes prepare in the background. Only an explicit archive
        # load opens a dialog; its first preview can extend that same dialog.

    def _finish_loading_progress(self):
        loading=getattr(self,'loading_progress',None)
        if loading is not None:
            loading.close();self.loading_progress=None
