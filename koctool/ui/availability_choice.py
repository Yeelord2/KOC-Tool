"""Separate visibility and editable hexadecimal unlock controls."""
from tkinter import ttk

class AvailabilityChoice(ttk.Frame):
    def __init__(self,parent,*,current,original,unlocks,hidden=2,state=None,command=None):
        super().__init__(parent)
        self.original=original;self.unlocks=tuple(unlocks);self.hidden=hidden
        self.classify=state or (lambda v:1 if v in (0,1) else 0 if v in (2,3,65535) else -1)
        self.command=command
        self.columnconfigure(1,weight=1)
        ttk.Label(self,text='Availability').grid(row=0,column=0,sticky='w',padx=(0,12),pady=3)
        self.kind=ttk.Combobox(self,state='readonly',values=('Always available','Game unlock','Hidden'),width=24)
        self.kind.grid(row=0,column=1,sticky='ew',pady=3)
        ttk.Label(self,text='Unlock value (hex)').grid(row=1,column=0,sticky='w',padx=(0,12),pady=3)
        values=tuple(dict.fromkeys((*self.unlocks,*(v for v in (current,original) if self.classify(v)==-1))))
        self.kind.configure(values=('Always available','Game unlock','Hidden') if values else ('Always available','Hidden'))
        self.allowed=values
        self.unlock=ttk.Combobox(self,values=tuple(f'{v:04X}' for v in values),width=24)
        self.unlock.grid(row=1,column=1,sticky='ew',pady=3)
        self.kind.bind('<<ComboboxSelected>>',self.changed)
        self.unlock.bind('<<ComboboxSelected>>',self.changed);self.unlock.bind('<FocusOut>',self.changed)
        self.set(current)
    def set(self,value):
        self.initial=value;self.initial_kind={1:'Always available',-1:'Game unlock',0:'Hidden'}[self.classify(value)]
        self.kind.set(self.initial_kind)
        candidate=value if self.classify(value)==-1 else self.original if self.classify(self.original)==-1 else self.unlocks[0] if self.unlocks else 0
        self.unlock.set(f'{candidate:04X}');self.enable()
    def enable(self):self.unlock.configure(state='normal' if self.kind.get()=='Game unlock' else 'disabled')
    def set_enabled(self,enabled):
        self.kind.configure(state='readonly' if enabled else 'disabled')
        self.unlock.configure(state='normal' if enabled and self.kind.get()=='Game unlock' else 'disabled')
    def changed(self,event=None):
        self.enable()
        if self.command:self.command()
    def value(self):
        if self.kind.get()=='Game unlock':
            try:value=int(self.unlock.get().strip(),16)
            except ValueError:raise ValueError('Enter a hexadecimal unlock value, for example 0004.') from None
            if value not in self.allowed:raise ValueError('Choose an unlock value supported by this field.')
            return value
        if self.kind.get()==self.initial_kind:return self.initial
        return self.hidden if self.kind.get()=='Hidden' else 0
