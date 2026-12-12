"""Checkbox cells, filters and the Part Details entry point for all part lists."""
from koctool.ui.theme import EDIT_CHANGED, EDIT_SAVED, ROW_FOREGROUND
from tkinter import ttk
from koctool.viewers.availability_status import effective_state,LABELS,MARKS
from koctool.model import part_availability as availability

class PartAvailability:
    def __init__(self,panel):
        self.panel=panel;self.layout=panel.layout;self.tree=panel.tree;self.filter=None
        self.tree.bind('<Button-1>',self.clicked,add='+')
        self.tree.bind('<Double-1>',self.double_clicked,add='+')
        self.tree.bind('<space>',lambda event:self.toggle_selected())
        self.tree.bind('<Return>',lambda event:self.edit_selected())
        from koctool.viewers.availability_status import configure_hidden
        configure_hidden(self.tree)
        self.tree.tag_configure('availability_changed',background=EDIT_CHANGED,foreground=ROW_FOREGROUND)
        self.tree.tag_configure('availability_saved',background=EDIT_SAVED,foreground=ROW_FOREGROUND)

    def create_filter(self,parent):
        ttk.Label(parent,text='Show').pack(side='left',padx=(12,6))
        self.filter=ttk.Combobox(parent,state='readonly',width=18,
            values=('All','Always available','Hidden','Game unlock'))
        self.filter.pack(side='left');self.filter.current(0)
        from koctool.viewers.unlock_filter import UnlockFilter
        self.unlock=UnlockFilter(parent,self.filter_changed,self.unlock_selected,self.tree,layout=self.layout,show=self.filter)

    def refresh_filter(self):
        if self.panel.cat is not None:
            self.unlock.update(self.values(i)[1] for i in range(len(self.layout.e.assets.category(self.panel.cat))))

    def unlock_selected(self):
        selected=[int(i) for i in self.tree.selection()];changed=0
        for index in selected:
            if not self.ready(index):continue
            mask,flag=self.values(index)
            if not mask:mask=availability.enabled_mask(self.layout.catalogue,self.panel.cat,index,mask)
            self.apply(index,mask,0,refresh=False);changed+=1
        self.panel.refresh();self.panel.selected();self.layout.queue_buttons()
        self.layout.e.status.set(f'{changed} selected entries unlocked.')

    def filter_changed(self):
        self.layout.stop_audio();self.panel.refresh();self.panel.selected()

    def matches(self,index):
        choice=self.filter.get() if self.filter is not None else 'All'
        expected={'Always available':1,'Hidden':0,'Game unlock':-1}.get(choice)
        return self.unlock.matches(self.values(index)[1]) and (expected is None or self.state(index)==expected)

    def values(self,index):
        c=self.layout.catalogue
        maskref,flagref=availability.refs(c,self.panel.cat,index)
        mask,flag=(self.layout.drafts.get(ref,c.read(ref)) for ref in (maskref,flagref))
        return mask,flag

    def state(self,index):
        mask,flag=self.values(index)
        return effective_state(self.layout,availability,flag,mask=mask)

    def cells(self,index):
        mask,flag=self.values(index);state=self.state(index)
        return MARKS[state],f'0x{mask:04X} · {LABELS[state]} ({flag:04X})' 

    def tags(self,index):
        c=self.layout.catalogue
        from koctool.model.part_details import detail_refs
        refs=detail_refs(c,self.panel.cat,index)
        from koctool.viewers.availability_status import status_tags
        states=[]
        for ref in refs:
            self.layout.remember_default(ref)
            value=self.layout.drafts.get(ref,c.read(ref))
            states.append(self.layout.row_changes.status(None,ref,value))
        group,row=self.panel.option(index)
        states.append(self.layout.row_status(group,row))
        return status_tags(self.state(index)==0,'changed' in states or any(ref in self.layout.drafts for ref in refs),
            'saved' in states,prefix='availability_')

    def clicked(self,event):
        if self.panel.cat is None:return
        iid=self.tree.identify_row(event.y);column=self.tree.identify_column(event.x)
        columns=self.tree.cget('displaycolumns')
        if not iid or not column.startswith('#'):return
        n=int(column[1:])-1
        if n<0 or n>=len(columns):return
        key=columns[n]
        if key not in ('enabled','flags'):return
        if hasattr(self.panel,'drag'):self.panel.drag.cancel()
        self.tree.selection_set(iid);self.tree.focus(iid);self.tree.focus_set()
        if key=='enabled':self.toggle(int(iid))
        return 'break'

    def double_clicked(self,event):
        if self.panel.cat is None:return
        iid=self.tree.identify_row(event.y);column=self.tree.identify_column(event.x)
        columns=self.tree.cget('displaycolumns')
        if not iid or not column.startswith('#') or not 0<int(column[1:])<=len(columns):return
        key=columns[int(column[1:])-1]
        if key not in ('id','order','name','category','enabled','flags'):return
        if hasattr(self.panel,'drag'):self.panel.drag.cancel()
        self.tree.selection_set(iid);self.tree.focus(iid);self.tree.focus_set()
        if key!='enabled':self.edit(int(iid))
        return 'break'

    def ready(self,index,inspect=False):
        e=self.layout.e
        if e.busy or e._pending_change or self.panel.cat is None:return False
        if not inspect and availability.protected(self.panel.cat,e.assets.category(self.panel.cat)[index],self.layout.catalogue.modern):
            e.status.set('Entrance calls 0136–014F retain their original availability.');return False
        return True

    def toggle_selected(self):
        selected=self.tree.selection()
        if selected:self.toggle(int(selected[0]))
        return 'break'

    def toggle(self,index):
        if not self.ready(index):return
        mask,flag=self.values(index)
        from koctool.model.availability_values import cycle,policy
        c=self.layout.catalogue;ref=availability.refs(c,self.panel.cat,index)[1]
        flag=cycle(self,ref,flag,c.default(ref),self.state(index),policy(c,ref),availability.hidden_flag(c.modern))
        mask=availability.enabled_mask(c,self.panel.cat,index,mask)
        self.apply(index,mask,flag)

    def apply(self,index,mask,flag,*,restore=False,refresh=True):
        if not self.ready(index):return
        c=self.layout.catalogue
        for ref,value in zip(availability.refs(c,self.panel.cat,index),(mask,flag)):
            self.layout.remember_default(ref)
            if restore:self.layout.restore_refs.add(ref)
            else:self.layout.restore_refs.discard(ref)
            if c.read(ref)==value:self.layout.drafts.pop(ref,None)
            else:self.layout.drafts[ref]=value
        if refresh:self.panel.refresh(index);self.layout.queue_buttons()

    def reset(self,index):
        if not self.ready(index,inspect=True):return
        c=self.layout.catalogue
        from koctool.model.part_details import detail_refs,ref as detail_ref
        defaults=availability.compatibility_defaults(c,self.panel.cat,index)
        for ref in detail_refs(c,self.panel.cat,index):
            value=defaults.get(ref,c.default(ref));self.layout.remember_default(ref);self.layout.restore_refs.add(ref)
            if c.read(ref)==value:self.layout.drafts.pop(ref,None)
            else:self.layout.drafts[ref]=value
        if self.panel.cat==0 and c.modern:self.layout.head_order.groups[index]=c.default(detail_ref(c,0,index,'subgroup'))
        self.panel.refresh(index);self.layout.queue_buttons()

    def edit_selected(self):
        selected=self.tree.selection()
        if selected:self.edit(int(selected[0]))

    def edit(self,index,enable=False):
        if not self.ready(index,inspect=True):return
        from koctool.viewers.part_details_dialog import PartDetailsDialog
        return PartDetailsDialog(self,index,enable)
