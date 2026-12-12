"""All native wrestler IDs with sortable, per-record availability controls."""
from koctool.ui.theme import EDIT_CHANGED, EDIT_SAVED, ROW_FOREGROUND
import tkinter as tk
from tkinter import ttk
from koctool.model import wrestler_availability as availability
from koctool.ui.tree_sort import TreeColumnSort
from koctool.viewers.availability_status import effective_state,LABELS,MARKS


class WrestlerAvailabilityPanel:
    model=availability
    title="Wrestlers"
    singular="Wrestler"
    description="All wrestler IDs, including hidden entries and empty custom slots."
    def __init__(self,layout,parent):
        self.layout=layout;self.e=layout.e;self.parent=parent;self.loading=False;self.items={};self.preview_key=None
        frame=ttk.LabelFrame(parent,text=self.title,padding=8);frame.pack(fill='both',expand=True)
        top=ttk.Frame(frame);top.pack(fill='x',pady=(0,8))
        ttk.Label(top,text='Roster').pack(side='left',padx=(0,6))
        self.banks=self.model.banks(layout.catalogue)
        self.bank=ttk.Combobox(top,state='readonly',values=[s for n,s in self.banks],width=35)
        self.bank.pack(side='left');self.bank.current(0)
        self.bank.bind('<<ComboboxSelected>>',self.bank_changed)
        if self.title=='Wrestlers':
            from koctool.viewers.created_capacity_dialog import CreatedCapacityDialog
            self.capacity_button=ttk.Button(top,text='Created-wrestler Slots...',command=lambda:CreatedCapacityDialog(self))
            self.capacity_button.pack(side='right')
        ttk.Label(frame,text=self.description+' Click a heading to sort.\n'
            'Click Enabled to cycle availability; double-click a name to open its editor. \u25a3 = Game unlock.',wraplength=800).pack(fill='x',pady=(0,8))
        search=ttk.Frame(frame);search.pack(fill='x',pady=(0,8))
        ttk.Label(search,text='Search').pack(side='left',padx=(0,6))
        self.query=tk.StringVar(parent,'');entry=ttk.Entry(search,textvariable=self.query)
        entry.pack(side='left',fill='x',expand=True);entry.bind('<KeyRelease>',lambda event:self.refresh())
        ttk.Label(search,text='Show').pack(side='left',padx=(12,6))
        self.filter=ttk.Combobox(search,state='readonly',width=18,values=('All','Always available','Hidden','Game unlock'))
        self.filter.pack(side='left');self.filter.current(0)
        table=ttk.Frame(frame);table.pack(fill='both',expand=True);table.rowconfigure(0,weight=1);table.columnconfigure(0,weight=1)
        columns=('id','name','category','enabled','availability')
        self.tree=ttk.Treeview(table,columns=columns,displaycolumns=columns,show='headings',selectmode='browse')
        for key,title,width in (('id',self.singular+' ID (hex)',110),('name',self.singular,275),('category','Promotion / Group',170),
                                ('enabled','Enabled',72),('availability','Availability Flags',220)):
            self.tree.heading(key,text=title);self.tree.column(key,width=width,minwidth=55,stretch=key=='name',anchor='center' if key in ('id','enabled') else 'w')
        from koctool.viewers.unlock_filter import UnlockFilter
        self.unlock=UnlockFilter(search,self.refresh,self.unlock_selected,self.tree,layout=self.layout,show=self.filter)
        self.sort=TreeColumnSort(self.tree,default='id',hex_columns=('id',));self.tree.grid(row=0,column=0,sticky='nsew')
        for direction,row,col,command in (('vertical',0,1,self.tree.yview),('horizontal',1,0,self.tree.xview)):
            bar=ttk.Scrollbar(table,orient=direction,command=command);bar.grid(row=row,column=col,sticky='ns' if row==0 else 'ew')
            self.tree.configure(**{'yscrollcommand' if row==0 else 'xscrollcommand':bar.set})
        from koctool.viewers.availability_status import configure_hidden
        configure_hidden(self.tree)
        self.tree.tag_configure('changed',background=EDIT_CHANGED,foreground=ROW_FOREGROUND)
        self.tree.tag_configure('saved',background=EDIT_SAVED,foreground=ROW_FOREGROUND)
        self.tree.bind('<<TreeviewSelect>>',self.selected);self.tree.bind('<Button-1>',self.clicked,add='+')
        self.tree.bind('<Double-1>',self.double_clicked,add='+');self.tree.bind('<space>',lambda event:self.toggle())
        self.tree.bind('<Return>',lambda event:self.edit_selected())
        actions=ttk.Frame(frame);actions.pack(fill='x',pady=8)
        self.details_button=ttk.Button(actions,text='Availability...',command=self.edit_selected);self.details_button.pack(side='right',padx=6)
        self.reset_button=ttk.Button(actions,text='Reset Selected',command=self.reset_selected);self.reset_button.pack(side='right')
        self.create_button=ttk.Button(actions,text='Create New Wrestler...',command=lambda:self.add_record('create'));self.create_button.pack(side='left',padx=6)
        self.copy_button=ttk.Button(actions,text='Copy to Normal Roster...',command=lambda:self.add_record('copy'));self.copy_button.pack(side='left',padx=6)
        self.attire_button=ttk.Button(actions,text='Add Attire...',command=lambda:self.add_record('attire'));self.attire_button.pack(side='left')
        from koctool.viewers.wrestler_import_dialog import open_wrestler_import
        self.import_wrestler_button=ttk.Button(actions,text='Import Wrestler...',command=lambda:open_wrestler_import(self.e,panel=self));self.import_wrestler_button.pack(side='left',padx=6)
        self.import_wrestler_button.pack_configure(before=self.attire_button)
        self.delete_button=ttk.Button(actions,text='Delete Wrestler',command=self.delete_wrestler,state='disabled');self.delete_button.pack(side='left',padx=6)
        if self.title!='Wrestlers':
            for button in (self.create_button,self.copy_button,self.attire_button,self.import_wrestler_button,self.delete_button):button.pack_forget()
        self.count=ttk.Label(frame);self.count.pack(fill='x',pady=(0,8))
        self.note=ttk.Label(frame,wraplength=800,text='Flags control this roster or menu only. Promotion availability and game-mode rules still apply.')
        self.note.pack(fill='x')
        parent.bind('<Map>',lambda event:self.activate() if event.widget is parent else None,add='+')

    @property
    def bank_id(self):return self.banks[self.bank.current()][0]

    def index(self):
        selected=self.tree.selection();return int(selected[0]) if selected else None

    def value(self,row):return self.layout.drafts.get(row.ref,self.layout.catalogue.read(row.ref))

    def state(self,row):return effective_state(self.layout,self.model,self.value(row),ref=row.ref)

    def bank_changed(self,event=None):
        self.query.set('');self.preview_key=None;self.refresh();self.selected()

    def activate(self):self.preview_key=None;self.refresh();self.selected()

    def refresh(self,selected=None):
        if not self.parent.winfo_ismapped():return
        if selected is None:selected=self.index()
        c=self.layout.catalogue;rows=self.model.rows(c,self.bank_id);self.items={r.id:r for r in rows}
        self.unlock.update(self.value(r) for r in rows)
        needle=self.query.get().strip().casefold();expected={'Always available':1,'Hidden':0,'Game unlock':-1}.get(self.filter.get())
        self.loading=True
        try:
            self.tree.delete(*self.tree.get_children())
            for row in rows:
                flag=self.value(row)
                if not self.unlock.matches(flag):continue
                if expected is not None and self.state(row)!=expected:continue
                if needle and needle not in f'{row.id:04x} {row.name} {row.promotion}'.casefold():continue
                from koctool.viewers.availability_status import status_tags
                tags=status_tags(self.state(row)==0,row.ref in self.layout.drafts,c.read(row.ref)!=c.default(row.ref))
                self.tree.insert('','end',iid=str(row.id),values=(f'{row.id:04X}',row.name,row.promotion,MARKS[self.state(row)],f'{LABELS[self.state(row)]} ({flag:04X})'),tags=tags)
            self.sort.apply();visible=self.tree.get_children()
            if visible:
                key=str(selected) if str(selected) in visible else visible[0]
                self.tree.selection_set(key);self.tree.focus(key);self.tree.see(key)
            self.count.configure(text=f'{len(visible)} of {len(rows)} entries. IDs are four-character hexadecimal values within the selected roster.')
        finally:self.loading=False
        self.selected();self.layout.queue_buttons()

    def selected(self,event=None):
        if self.loading or not self.parent.winfo_ismapped():return
        row=self.items.get(self.index());ready=row is not None and not row.reserved
        self.copy_button.state(['!disabled' if ready else 'disabled'])
        from koctool.model.wrestler_deletions import can_delete
        deletable=self.title=='Wrestlers' and row is not None and not self.e.busy and can_delete(self.e.assets,self.bank_id,row.id)
        self.delete_button.state(['!disabled' if deletable else 'disabled'])
        count=self.e.assets.text.read(self.bank_id)[16+row.id*64+10] if row and self.layout.catalogue.modern else 4
        self.attire_button.state(['!disabled' if ready and self.bank_id==2000 and count<4 else 'disabled'])
        for button in (self.details_button,self.reset_button):button.state(['!disabled' if ready else 'disabled'])
        self.note.configure(text=('Empty custom-wrestler slot: reserved for wrestlers created in the game.' if row and row.reserved else
            'These are base-roster flags. Match Maker selects its booking roster from scenario membership, show eligibility, group limits and current champions.' if self.bank_id==2019 else
            'Edit Mode samples have separate menu flags. Changes here apply to this menu only.' if self.bank_id==2006 else
            'Flags control this roster only. Promotion availability and game-mode rules still apply.'))
        key=(self.bank_id,row.id if row else None,id(self.e.assets.text.data))
        if key==self.preview_key:return
        self.preview_key=key
        if row is None or row.appearance is None:self.layout.show_model(False);return
        try:
            self.e.selection=row.appearance.selection(self.e.assets);self.e.whole.set(True)
            self.layout.show_model(True);self.e._request_frame()
        except (ValueError,IndexError,StopIteration) as exc:
            self.layout.show_model(False);self.e.status.set(str(exc))

    def ready(self,row):return row is not None and not row.reserved and not self.e.busy and not self.e._pending_change

    def apply(self,row,value,restore=False,refresh=True):
        if not self.ready(row):return
        c=self.layout.catalogue
        try:c.edited(row.ref,value)
        except ValueError as exc:self.e._failed(exc);return
        self.layout.remember_default(row.ref)
        if restore:self.layout.restore_refs.add(row.ref)
        else:self.layout.restore_refs.discard(row.ref)
        if c.read(row.ref)==value:self.layout.drafts.pop(row.ref,None)
        else:self.layout.drafts[row.ref]=value
        if refresh:self.refresh(row.id)

    def unlock_selected(self):
        rows=[self.items[int(i)] for i in self.tree.selection()]
        for row in rows:self.apply(row,0,refresh=False)
        self.refresh()

    def toggle(self):
        row=self.items.get(self.index())
        if self.ready(row):
            from koctool.model.availability_values import cycle,policy
            c=self.layout.catalogue
            self.apply(row,cycle(self,row.ref,self.value(row),c.default(row.ref),self.state(row),policy(c,row.ref),2 if c.modern or row.ref.kind=='referee_availability' else 0xFFFF))
        return 'break'

    def clicked(self,event):
        if self.tree.identify_region(event.x,event.y)!='cell':return
        iid=self.tree.identify_row(event.y);column=self.tree.identify_column(event.x)
        if iid and column=='#4':
            self.tree.selection_set(iid);self.tree.focus(iid);self.tree.focus_set();return self.toggle()

    def double_clicked(self,event):
        if self.tree.identify_region(event.x,event.y)!='cell':return
        iid=self.tree.identify_row(event.y)
        if iid:self.tree.selection_set(iid);self.tree.focus(iid)
        if iid:
            column=self.tree.identify_column(event.x)
            if column=='#2':self.open_record()
            elif column!='#4':self.edit_selected()
        return 'break'

    def open_record(self):
        row=self.items.get(self.index())
        if not self.ready(row):return
        if self.title!='Wrestlers':return self.edit_selected()
        if row.appearance is not None and self.e.flush_to_memory():
            self.e.app.open_wrestler_editor(wrestler=(row.appearance.file,row.appearance.roster))

    def edit_selected(self):
        row=self.items.get(self.index())
        if not self.ready(row):return
        c=self.layout.catalogue;current=self.value(row);original=c.default(row.ref)
        from koctool.model.availability_values import policy
        from koctool.ui.availability_dialog import availability_dialog
        return availability_dialog(self.e.window,title=self.singular+' Availability',
            name=f'{row.id:04X} - {row.name}',current=current,original=original,
            unlocks=policy(c,row.ref),hidden=2 if c.modern or row.ref.kind=='referee_availability' else 0xFFFF,state=lambda v:self.model.state(v,c.modern),
            apply=lambda value:self.apply(row,value),
            help_text=getattr(self,'availability_help','Choose availability and a hexadecimal unlock value. The table shows the stored flag; project Unlock overrides apply separately.'))

    def add_record(self,operation):
        row=self.items.get(self.index())
        if operation=='create':
            if self.e.busy or self.e._pending_change:return
            from koctool.model.wrestler_records import WrestlerRecords
            starters=[r.appearance for r in WrestlerRecords(self.e.assets).visible_rows if r.appearance.costume==1]
            if not starters:
                self.e._failed(ValueError('No complete starter wrestler is available.'));return
            starter=next((a for a in starters if (a.file,a.roster)==(self.bank_id,row.id if row else None)),starters[0])
            from koctool.viewers.wrestler_add_dialog import AddWrestlerDialog
            return AddWrestlerDialog(self.e,starter.file,starter.roster,operation=operation,panel=self)
        if not self.ready(row):return
        from koctool.viewers.wrestler_add_dialog import AddWrestlerDialog
        return AddWrestlerDialog(self.e,self.bank_id,row.id,operation=operation,panel=self)

    def delete_wrestler(self):
        row=self.items.get(self.index())
        if row is None:return
        from koctool.viewers.wrestler_delete import delete_wrestler
        delete_wrestler(self.e,self.bank_id,row.id,panel=self)

    def reset_selected(self):
        row=self.items.get(self.index())
        if self.ready(row):self.apply(row,self.layout.catalogue.default(row.ref),restore=True)

    @property
    def can_reset(self):
        c=self.layout.catalogue
        return any(self.value(row)!=c.default(row.ref) for row in self.model.rows(c,self.bank_id) if not row.reserved)

    def reset_defaults(self):
        if self.e.busy or self.e._pending_change:return
        c=self.layout.catalogue
        for row in self.model.rows(c,self.bank_id):
            if row.reserved:continue
            self.layout.remember_default(row.ref);self.layout.restore_refs.add(row.ref);value=c.default(row.ref)
            if value==c.read(row.ref):self.layout.drafts.pop(row.ref,None)
            else:self.layout.drafts[row.ref]=value
        self.refresh();self.e.status.set('Wrestler availability in this roster reset to ISO defaults.')
