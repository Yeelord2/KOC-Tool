"""Read-only, persistent source wrestler preview for the import review."""
from threading import Event
import tkinter as tk
from tkinter import ttk

from koctool.model.wrestler_import import snapshot
from koctool.model.wrestler_records import WrestlerRecords
from koctool.ui.jobs import BackgroundJobs
from koctool.viewers.EditModeViewer import PartViewport


class WrestlerImportPreview:
    def __init__(self, window, parent):
        self.window = window
        self.closed = False
        self.assets = self.records = self.result = None
        self.rows = []
        self.pending = False
        self.error = None
        self.generation = 0
        self.cancelled = Event()
        self.request_job = None
        self.jobs = BackgroundJobs(window)

        self.frame = ttk.LabelFrame(parent, text='Wrestler Preview', padding=8)
        controls = ttk.Frame(self.frame)
        controls.pack(fill='x', pady=(0, 6))
        ttk.Label(controls, text='Attire').pack(side='left', padx=(0, 5))
        self.attire = ttk.Combobox(controls, state='disabled', width=10)
        self.attire.pack(side='left')
        self.attire.bind('<<ComboboxSelected>>', self.queue)
        self.mode = ttk.Combobox(controls, state='readonly', width=12,
                                 values=('Match', 'Entrance'))
        self.mode.current(0)
        self.mode.pack(side='left', padx=(10, 0))
        self.mode.bind('<<ComboboxSelected>>', self.queue)
        ttk.Label(self.frame, text='Drag to rotate. Scroll to zoom.').pack(anchor='w', pady=(0, 6))
        self.caption = ttk.Label(self.frame, text='', anchor='w', width=1,
                                 wraplength=360, padding=(0, 6))
        self.caption.pack(side='bottom', fill='x')
        self.host = ttk.Frame(self.frame, width=410, height=470)
        self.host.pack(fill='both', expand=True)
        self.host.pack_propagate(False)
        self.viewer = PartViewport(self.host, ttk.Frame(self.frame), controls=True)
        self.empty = tk.Label(self.host, text='Choose a source wrestler.',
                              background='#606060', foreground='white',
                              wraplength=300, font=('Segoe UI', 11))
        self.frame.bind('<Configure>', self.resize)
        self._show(False)

    def resize(self, event):
        width = max(100, event.width - 24)
        self.caption.configure(wraplength=width)
        self.empty.configure(wraplength=width)

    def _show(self, visible):
        if visible:
            self.empty.pack_forget()
            self.viewer.viewport_container.pack(fill='both', expand=True)
            self.viewer.queue_redraw()
        else:
            self.viewer.viewport_container.pack_forget()
            self.empty.pack(fill='both', expand=True)

    def cancel(self):
        self.cancelled.set()
        self.generation += 1
        self.pending = False
        if self.request_job is not None:
            self.window.after_cancel(self.request_job)
            self.request_job = None

    def clear(self, message='Choose a source wrestler.'):
        self.cancel()
        self.assets = self.records = self.result = None
        self.rows = []
        self.error = None
        self.attire.configure(values=(), state='disabled')
        self.attire.set('')
        self.caption.configure(text='')
        self.empty.configure(text=message)
        self.viewer._scope = None
        self._show(False)

    def set_source(self, assets):
        self.clear()
        # Rendering uses its own caches while Check Import inspects the source.
        self.assets = snapshot(assets)
        self.records = WrestlerRecords(self.assets)

    def select_wrestler(self, row):
        if self.closed or self.records is None:
            return
        previous = self.attire.current()
        # Some native mode tables contain stored duplicates of an attire.
        # Prefer the same first record used by the normal wrestler browser.
        costumes = {}
        for candidate in self.records.rows:
            if candidate.wrestler_key == row.wrestler_key:
                costumes.setdefault(candidate.appearance.costume, candidate)
        self.rows = [costumes[k] for k in sorted(costumes)]
        self.attire.configure(values=[f'Attire {r.appearance.costume}' for r in self.rows],
                              state='readonly' if self.rows else 'disabled')
        if self.rows:
            self.attire.current(previous if 0 <= previous < len(self.rows) else 0)
        else:
            self.attire.set('')
        self.queue()

    def queue(self, event=None):
        if self.closed:
            return
        self.cancel()
        if not self.rows or self.attire.current() < 0:
            self.result = None
            self.empty.configure(text='No stored attire for this wrestler.')
            self._show(False)
            return
        self.pending = True
        self.error = None
        row = self.rows[self.attire.current()].appearance
        self.caption.configure(text=f'Loading {row.roster:04X} - {row.name}...')
        self.request_job = self.window.after(100, self.request)

    def request(self):
        self.request_job = None
        if self.closed or not self.rows:
            return
        row = self.rows[self.attire.current()]
        generation = self.generation
        self.cancelled = cancelled = Event()
        try:
            state = self.records.selection(row)
            state.active = 15 if self.mode.get() == 'Entrance' else 4
        except (ValueError, IndexError, KeyError) as exc:
            self.failed(exc)
            return
        assets = self.assets
        caption = f'{row.appearance.roster:04X} - {row.appearance.name}'

        def work():
            if cancelled.is_set():
                return None
            return assets.prepare(state, cancelled, complete=True)

        def ready(result):
            if self.closed or cancelled.is_set() or generation != self.generation:
                return
            if result is None:
                self.failed(ValueError('No model data for this attire.'))
                return
            try:
                self.viewer.show_result(result, True, preserve_view=True)
            except Exception as exc:
                self.failed(exc)
                return
            self.result = result
            self.pending = False
            self.caption.configure(text=caption)
            self._show(True)

        def failed(exc):
            if not self.closed and not cancelled.is_set() and generation == self.generation:
                self.failed(exc)

        self.jobs.submit(work, ready, failed)

    def failed(self, exc):
        self.pending = False
        self.error = exc
        self.result = None
        self.caption.configure(text=str(exc))
        self.empty.configure(text='Preview unavailable for this selection.')
        self._show(False)

    def dispose(self):
        if self.closed:
            return
        self.closed = True
        self.cancel()
        self.jobs.close()
        self.viewer.dispose()
        self.assets = self.records = self.result = None
        self.rows = []
