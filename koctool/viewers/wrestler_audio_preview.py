"""Nonblocking, single-sound Play/Stop controls for the Wrestler Editor."""
import threading
from tkinter import ttk
from koctool.ui.jobs import BackgroundJobs
from koctool.model.wrestler_audio import prepare_audio
from koctool.viewers.ArchivePreview import PCMTransport


class WrestlerAudioPreview:
    def __init__(self,editor):
        self.editor=editor;self.buttons={};self.active=None;self.transport=None
        self.cancelled=threading.Event();self.timer=None;self.closed=False
        self.jobs=BackgroundJobs(editor.window)

    def add(self,parent,key,var,*,inline=False):
        button=ttk.Button(parent,text='Play',width=8,command=lambda:self.play(key))
        if inline:
            # Appearance rows reserve a fixed-width palette column. Its old
            # 24-pixel height can clip themed buttons at the current DPI.
            parent.configure(height=max(parent.winfo_reqheight(),button.winfo_reqheight()))
        button.pack(side='left' if inline else 'right',padx=(3 if inline else 6,0));self.buttons[key]=button
        var.trace_add('write',lambda *a:self.selection_changed(key))
        self.selection_changed(key)
        return button

    def selection_changed(self,key):
        if self.active==key:self.stop()
        button=self.buttons.get(key)
        if button is not None and button.winfo_exists():
            value=int(self.editor.detail_vars[key].get())
            button.configure(state='disabled' if value==65535 else 'normal')

    def stop(self):
        self.cancelled.set()
        if self.timer:self.editor.window.after_cancel(self.timer);self.timer=None
        if self.transport:self.transport.stop();self.transport=None
        button=self.buttons.get(self.active)
        if button is not None and button.winfo_exists():button.configure(text='Play')
        self.active=None

    def play(self,key):
        previous=self.active;self.stop()
        if previous==key or self.closed:return
        e=self.editor;value=int(e.detail_vars[key].get())
        if value==65535:return
        self.active=key;self.cancelled=token=threading.Event()
        self.buttons[key].configure(text='Stop')
        details=e.records.details;path=e.project_iso
        edits,files=dict(e.app.archive_edits),dict(e.app.replaced_files)
        def ready(result):
            if token.is_set() or self.closed or result is None:return
            try:
                self.transport=PCMTransport(*result);self.transport.play_pause();self.tick()
            except Exception as exc:failed(exc)
        def failed(exc):
            if token.is_set() or self.closed:return
            self.stop();e.status.set('Audio Preview: '+str(exc))
        self.jobs.submit(lambda:prepare_audio(details,key,value,path,edits,files,token),ready,failed)

    def tick(self):
        self.timer=None
        if not self.transport or not self.transport.playing:self.stop();return
        self.timer=self.editor.window.after(100,self.tick)

    def close(self):
        self.closed=True;self.stop();self.jobs.close()
