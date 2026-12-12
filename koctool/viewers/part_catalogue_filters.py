"""Category and duplicate-ID filtering, shared by Edit Mode Parts tables."""
from collections import Counter
from dataclasses import dataclass
from tkinter import ttk

@dataclass
class PartFilterState:
    category:str='All'
    duplicates:str='All'

class PartCatalogueFilters:
    def __init__(self,panel,parent):
        self.panel=panel
        if not hasattr(panel.layout,'part_filters'):panel.layout.part_filters=PartFilterState()
        self.state=panel.layout.part_filters;self.categories={};self.ids={};self.counts={}
        ttk.Label(parent,text='Category').pack(side='left',padx=(0,6))
        self.category=ttk.Combobox(parent,state='readonly',width=28,values=('All',))
        self.category.pack(side='left');self.category.set('All')
        self.category.bind('<<ComboboxSelected>>',self.changed)
        ttk.Label(parent,text='Duplicate Part ID').pack(side='left',padx=(12,6))
        self.duplicates=ttk.Combobox(parent,state='readonly',width=18,values=('All','Duplicates only','Unique only'))
        self.duplicates.pack(side='left');self.duplicates.set('All')
        self.duplicates.bind('<<ComboboxSelected>>',self.changed)

    def changed(self,event=None):
        self.state.category=self.category.get();self.state.duplicates=self.duplicates.get()
        self.panel.layout.stop_audio();self.panel.refresh();self.panel.selected()

    def update(self,rows):
        self.categories={index:category for index,row,category in rows}
        self.ids={index:row['source']&0xffff for index,row,category in rows}
        # Count before Search, Show, Unlock and Category filters so all aliases
        # of a native ID qualify, even if another alias is currently hidden.
        self.counts=Counter(self.ids.values())
        categories=tuple(sorted(set(self.categories.values()),key=str.casefold))
        if self.state.category not in categories:self.state.category='All'
        self.category.configure(values=('All',*categories));self.category.set(self.state.category)
        self.duplicates.set(self.state.duplicates)

    def matches(self,index):
        if self.state.category!='All' and self.categories[index]!=self.state.category:return False
        count=self.counts[self.ids[index]]
        return count>1 if self.state.duplicates=='Duplicates only' else count==1 if self.state.duplicates=='Unique only' else True
