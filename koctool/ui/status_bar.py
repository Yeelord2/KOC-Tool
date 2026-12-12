"""The main window's compact, single-border status bar used throughout the app."""
import re
import tkinter as tk
from tkinter import ttk
from koctool.ui.theme import install_theme


class StatusBar(ttk.Frame):
    def __init__(self,parent,*,text='',textvariable=None,right='',rightvariable=None):
        install_theme(parent)
        super().__init__(parent,relief='sunken',borderwidth=1,style='Status.TFrame')
        self._koc_status_bar=True
        self.right=ttk.Label(self,text=right,anchor='e',style='Status.TLabel',**({'textvariable':rightvariable} if rightvariable is not None else {}))
        self.right.pack(side='right')
        self.message=tk.StringVar(self, self.clean(text))
        self.source=textvariable;self.source_trace=None
        if textvariable is not None:
            self.message.set(self.clean(textvariable.get()))
            self.source_trace=textvariable.trace_add('write',self.sync)
        self.left=ttk.Label(self,anchor='w',style='Status.TLabel',textvariable=self.message)
        self.bind('<Destroy>',self.dispose,add='+')
        self.left.pack(side='left',fill='x',expand=True)


    def sync(self,*_):
        if self.source is None or self.message is None:return
        value=self.clean(self.source.get())
        if value!=self.message.get():self.message.set(value)

    def pack_configure(self,cnf=None,**kwargs):
        # Reserve the footer before expanding bodies, even when constructed last.
        options=dict(cnf or {});options.update(kwargs);options.setdefault('side','bottom')
        siblings=[w for w in self.master.pack_slaves() if w is not self]
        if siblings and 'before' not in options and 'after' not in options:
            options['before']=siblings[0]
        return super().pack_configure(**options)

    pack=pack_configure


    @staticmethod
    def clean(text):
        if re.match(r'^(loading|reading|preparing|rendering|decoding|opening|updating (preview|model))\b',text,re.I):return ''
        return text
    def dispose(self,event):
        if event.widget is not self:return
        if self.source_trace is not None:
            self.source.trace_remove('write',self.source_trace);self.source_trace=None
        # Destroy Tk variables here on the UI thread, before a background
        # allocation can collect a cycle containing the closed editor.
        self.source=None;self.message=None
