"""Shared availability selections and exact native unlock-number filtering."""
from dataclasses import dataclass
from tkinter import ttk


@dataclass
class AvailabilityFilterState:
    show: str = 'All'
    unlock: str = 'All'


class UnlockFilter:
    def __init__(self,parent,refresh,unlock,tree,*,layout,show):
        if not hasattr(layout,'availability_filters'):
            layout.availability_filters=AvailabilityFilterState()
        self.state=layout.availability_filters
        self.show=show
        self.refresh=refresh
        self.show.bind('<<ComboboxSelected>>',self.show_changed)
        ttk.Label(parent,text='Unlock').pack(side='left',padx=(12,6))
        self.box=ttk.Combobox(parent,state='readonly',width=8,values=('All',))
        self.box.pack(side='left');self.box.current(0)
        self.box.bind('<<ComboboxSelected>>',self.unlock_changed)
        self.button=ttk.Button(parent,text='Unlock Selected',command=unlock)
        self.button.pack(side='left',padx=(8,0))
        tree.configure(selectmode='extended')
        def select_all(event):tree.selection_set(tree.get_children());return 'break'
        tree.bind('<Control-a>',select_all)
        tree.bind('<Control-A>',select_all)

    def show_changed(self,event=None):
        self.state.show=self.show.get()
        self.refresh()

    def unlock_changed(self,event=None):
        self.state.unlock=self.box.get()
        self.refresh()

    def update(self,flags):
        # Called only by the visible table, before filtering its rows. Hidden
        # pages must not clear a selection that is valid on the active page.
        values=tuple(sorted({f'{n:04X}' for n in flags if 0<=n<=0xFFFF}))
        if self.state.unlock not in values:self.state.unlock='All'
        self.show.set(self.state.show)
        self.box.configure(values=('All',*values))
        self.box.set(self.state.unlock)

    def matches(self,flag):return self.box.get()=='All' or self.box.get()==f'{flag:04X}'
