"""Progress dialog shared by file operations and viewers."""
from koctool.ui.window_layout import window_header
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk
import threading
from queue import SimpleQueue, Empty
from koctool.ui.theme import action_bar, install_theme, WINDOW_PADDING

class ProgressDialog:
    def __init__(self, parent, title="Working", message="Please wait...", show_cancel=False, mode="indeterminate"):
        self.cancelled = False
        self._cancel_callback = None
        self._ui_thread = threading.get_ident()
        self._updates = SimpleQueue()
        self._closed = False
        self._update_job = None

        self.top = tk.Toplevel(parent)
        self.top.withdraw()
        self.top.title(title)
        window_header(self.top,title)
        self.top.resizable(False, False)

        self.top.transient(parent)
        self._previous_grab=parent.grab_current()
        self.top.grab_set()
        install_theme(self.top)

        actions = action_bar(self.top) if show_cancel else None
        content = ttk.Frame(self.top, padding=WINDOW_PADDING)
        content.pack(fill=tk.BOTH, expand=True)

        message_host=ttk.Frame(content,height=72)
        message_host.pack(fill='x',pady=(0,12));message_host.pack_propagate(False)
        self.label=ttk.Label(message_host,text=message,anchor='nw',justify='left',wraplength=376)
        self.label.pack(fill='both',expand=True)

        # Progress bar (centered)
        self.pb = ttk.Progressbar(
            content,
            length=300,
            mode=mode,
            maximum=100
        )
        self.pb.pack(fill='x')

        if str(mode).lower()=='indeterminate':self.pb.start()

        if show_cancel:
            self.cancel_btn = ttk.Button(
                actions,
                text="Cancel",
                width=12,
                command=self._on_cancel
            )
            self.cancel_btn.pack(side='right')
            self.top.protocol("WM_DELETE_WINDOW", self._on_cancel)
        else:
            self.top.protocol("WM_DELETE_WINDOW", lambda: None)

        self.top.update_idletasks()
        show_centered(self.top, width=max(400,self.top._koc_header.winfo_reqwidth()), height=self.top.winfo_reqheight())

        self._update_job = self.top.after(30, self._drain_updates)

    def _drain_updates(self):
        self._update_job = None
        latest = {}
        try:
            while True:
                kind, value = self._updates.get_nowait()
                latest[kind] = value
        except Empty:
            pass
        if 'close' in latest:
            self.close()
            return
        if 'text' in latest:
            self.set_text(latest['text'])
        if 'progress' in latest:
            self.set_progress(latest['progress'])
        if not self._closed:
            self._update_job = self.top.after(30, self._drain_updates)

    def _on_cancel(self):
        if self.cancelled or self._closed:return
        self.cancelled = True
        try:
            self.cancel_btn.config(state="disabled")
        except Exception:
            pass

        # Give immediate user feedback
        try:
            self.label.config(text="Cancelling...")
        except Exception:
            pass

        if callable(self._cancel_callback):
            self._cancel_callback()

    def set_cancel_callback(self, callback):
        self._cancel_callback = callback

    def set_text(self, text: str):
        if self._closed:
            return
        if threading.get_ident() != self._ui_thread:
            self._updates.put(('text', text))
            return
        self.label.config(text=text)

    def set_progress(self, value: float):
        if self._closed:
            return
        if threading.get_ident() != self._ui_thread:
            self._updates.put(('progress', value))
            return
        v = max(0.0, min(100.0, float(value)))
        if str(self.pb["mode"])=="indeterminate":
            self.pb.stop();self.pb.configure(mode="determinate")
        self.pb["value"] = v

    def close(self):
        if self._closed:
            return
        if threading.get_ident() != self._ui_thread:
            self._updates.put(('close', None))
            return
        self._closed = True
        if self._update_job:
            self.top.after_cancel(self._update_job)
            self._update_job = None
        try:
            # If indeterminate, stop its internal animation
            try:
                self.pb.stop()
            except Exception:
                pass
            if self.top.grab_current() is self.top:
                self.top.grab_release()
                previous=self._previous_grab
                if previous is not None and previous.winfo_exists() and previous.winfo_viewable():previous.grab_set()
        except Exception:
            pass
        try:
            self.top.destroy()
        except Exception:
            pass
