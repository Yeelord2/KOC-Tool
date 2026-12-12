"""One ordered, atomic editor for a garment's complete linked-part chain."""
from koctool.ui.window_layout import window_header
from koctool.ui.theme import ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk
from koctool.model import part_details as details


class PartChainDialog:
    def __init__(self, parent, container=None):
        self.parent=parent;self.c=parent.c;self.root=(parent.cat,parent.index)
        self.embedded=container is not None;self.base_drafts=dict(parent.chain_drafts)
        self.rows={str(cat):parent.link_rows(cat) for cat in details.LINK_CATEGORIES}
        code,index=parent.link_values();self.rows[str(parent.cat)][parent.index].update(link_category=code,link_index=index)
        try:self.chain=details.link_chain(self.rows,*self.root)
        except ValueError:self.chain=[self.root]
        self.dependents={key:self.rows[str(key[0])][key[1]]['link_category']<-1 for key in self.chain}
        self.closed=False;self.loading=True;self.dirty=False
        if self.embedded:
            w=self.window=ttk.Frame(container);w.pack(fill='both',expand=True)
        else:
            w=self.window=tk.Toplevel(parent.window);w.withdraw();w.title('Edit Part Chain');w.transient(parent.window)
            w.geometry('850x650');w.minsize(700,540);w._part_chain=self
            window_header(w,'Edit Part Chain')
        body=ttk.Frame(w,padding=12);body.pack(fill='both',expand=True)
        ttk.Label(body,text='The selected part stays first. Selecting it in-game follows the chain below.',wraplength=565).pack(anchor='w')
        table=ttk.Frame(body);table.pack(fill='both',expand=True,pady=10)
        self.tree=ttk.Treeview(table,columns=('category','row','set','name','mask','dependent'),show='headings',selectmode='browse')
        for key,label,width in (('category','Body Part',130),('row','Row ID',65),('set','Texture Set',80),('name','Part',250),('mask','Shapes',65),('dependent','Dependent',90)):
            self.tree.heading(key,text=label);self.tree.column(key,width=width,stretch=key=='name')
        scroll=ttk.Scrollbar(table,command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.selected)
        self.tree.bind('<Double-1>',lambda event:self.edit_part.focus_set())
        bar=ttk.Frame(body);bar.pack(fill='x')
        self.up=ttk.Button(bar,text='Move Up',command=lambda:self.move(-1));self.up.pack(side='left')
        self.down=ttk.Button(bar,text='Move Down',command=lambda:self.move(1));self.down.pack(side='left',padx=6)
        self.remove_button=ttk.Button(bar,text='Remove',command=self.remove);self.remove_button.pack(side='left')
        ttk.Button(bar,text='Recommended Order',command=self.recommend).pack(side='left',padx=6)
        ttk.Button(bar,text='Use Current Outfit',command=self.current_outfit).pack(side='left')
        edit=ttk.LabelFrame(body,text='Edit selected link',padding=8);edit.pack(fill='x',pady=(8,0));edit.columnconfigure(0,weight=1)
        self.edit_part=ttk.Combobox(edit,state='readonly',height=16);self.edit_part.grid(row=0,column=0,sticky='ew')
        self.edit_part.bind('<<ComboboxSelected>>',lambda event:self.preview_candidate('edit'))
        self.edit_button=ttk.Button(edit,text='Update Selected',command=self.replace_selected);self.edit_button.grid(row=0,column=1,padx=(8,0))
        self.dependent=tk.BooleanVar(w);self.dependent_box=ttk.Checkbutton(body,text='Selected part is dependent on its garment',variable=self.dependent,command=self.change_dependency)
        self.dependent_box.pack(anchor='w',pady=(8,4))
        ttk.Label(body,text='Recommended order: starting part → Chest → Right Elbow → Left Elbow → Right Wrist → Left Wrist → Lower Body → Right Knee → Left Knee → Boots. Only included categories are used.',wraplength=565).pack(anchor='w',pady=(4,8))
        add=ttk.LabelFrame(body,text='Add a linked part',padding=8);add.pack(fill='x');add.columnconfigure(1,weight=1)
        self.category=ttk.Combobox(add,state='readonly',width=20);self.category.grid(row=0,column=0,padx=(0,8));self.category.bind('<<ComboboxSelected>>',self.part_choices)
        self.part=ttk.Combobox(add,state='readonly',height=16);self.part.grid(row=0,column=1,sticky='ew')
        self.part.bind('<<ComboboxSelected>>',lambda event:self.preview_candidate('add'))
        self.add_button=ttk.Button(add,text='Add',command=self.add);self.add_button.grid(row=0,column=2,padx=(8,0))
        ttk.Button(add,text='Find Matching Parts',command=self.find_matching).grid(row=1,column=0,columnspan=3,sticky='w',pady=(8,0))
        self.message=ttk.Label(body,wraplength=565,justify='left');self.message.pack(fill='x',pady=8)
        footer=ttk.Frame(body);footer.pack(fill='x')
        self.apply_button=ttk.Button(footer,text='Use Chain',command=self.apply)
        if not self.embedded:
            ttk.Button(footer,text='Cancel',command=self.close).pack(side='right')
            self.apply_button.pack(side='right',padx=(0,8))
        ttk.Label(body,text='Changes stay in Part Details until Apply. Cancel discards them. Availability and colors stay as set on each part.' if self.embedded else 'Use Chain stages links in Part Details. Apply there keeps the whole chain; Cancel there discards it.',wraplength=565).pack(fill='x',pady=(8,0))
        if not self.embedded:w.protocol('WM_DELETE_WINDOW',self.close);w.bind('<Escape>',lambda event:self.close())
        self.refresh();self.loading=False
        from koctool.ui.windows import show_centered
        if not self.embedded:show_centered(w);w.grab_set()

    def reset_defaults(self):
        self.loading=True;self.base_drafts={}
        self.rows={str(cat):self.parent.link_rows(cat) for cat in details.LINK_CATEGORIES}
        code,index=self.parent.link_values();self.rows[str(self.parent.cat)][self.parent.index].update(link_category=code,link_index=index)
        try:self.chain=details.link_chain(self.rows,*self.root)
        except ValueError:self.chain=[self.root]
        self.dependents={key:self.rows[str(key[0])][key[1]]['link_category']<-1 for key in self.chain}
        self.dirty=False;self.refresh();self.loading=False

    def index(self):
        selected=self.tree.selection();return int(selected[0]) if selected else None

    def refresh(self,selected=0):
        if not self.loading:self.dirty=True
        self.tree.delete(*self.tree.get_children())
        for pos,(cat,index) in enumerate(self.chain):
            row=self.rows[str(cat)][index]
            self.tree.insert('','end',iid=str(pos),values=(details.LINK_CATEGORIES[cat],f'{index:04X}',f"{row['source']:04X}",row['name'],f"{row['mask']:04X}",'Yes' if self.dependents[(cat,index)] else 'No'))
        selected=min(selected,len(self.chain)-1);self.tree.selection_set(str(selected));self.tree.see(str(selected))
        self.categories=[cat for cat in details.LINK_CATEGORIES if cat not in {c for c,i in self.chain}]
        self.category.configure(values=[details.LINK_CATEGORIES[c] for c in self.categories],state='readonly' if self.categories else 'disabled')
        if self.categories:self.category.current(0);self.part_choices()
        else:self.category.set('');self.part.set('');self.part.configure(values=(),state='disabled')
        self.add_button.state(['!disabled' if self.categories else 'disabled']);self.selected()
        values=self.validate()
        if self.embedded and self.dirty and values is not None:self.stage(values)

    def selected(self,event=None):
        if self.parent.chain_preview:
            self.parent.chain_preview.clear();self.parent.queue_preview()
        index=self.index()
        if index is None:return
        self.dependent.set(self.dependents[self.chain[index]])
        self.up.state(['!disabled' if index>1 else 'disabled'])
        self.down.state(['!disabled' if 0<index<len(self.chain)-1 else 'disabled'])
        self.remove_button.state(['!disabled' if index else 'disabled'])
        cat,row=self.chain[index]
        self.edit_part.configure(values=[f"{i:04X} · {r['source']:04X} · {r['name']}" for i,r in enumerate(self.rows[str(cat)])],state='readonly' if index else 'disabled')
        self.edit_part.current(row);self.edit_button.state(['!disabled' if index else 'disabled'])

    def preview_candidate(self,mode):
        """Render a tentative chain without changing the staged links."""
        if self.loading or self.closed:return
        chain=list(self.chain);dependent=[self.dependents[key] for key in chain]
        if mode=='edit':
            pos=self.index();index=self.edit_part.current()
            if not pos or index<0:return
            chain[pos]=(chain[pos][0],index)
        else:
            if self.category.current()<0 or self.part.current()<0:return
            chain.append((self.categories[self.category.current()],self.part.current()));dependent.append(True)
        try:
            self.parent.chain_preview=details.chain_values(self.c,self.rows,chain,dependent)
            self.message.configure(text='Previewing the selected part. '+('Update Selected' if mode=='edit' else 'Add')+' keeps this link in the chain.',foreground='')
        except ValueError as exc:
            self.parent.chain_preview.clear();self.message.configure(text=str(exc),foreground=ERROR_FOREGROUND)
        self.parent.queue_preview()

    def replace_selected(self):
        pos=self.index();index=self.edit_part.current()
        if not pos or index<0:return
        old=self.chain[pos];key=(old[0],index)
        self.dependents[key]=self.dependents[old];self.chain[pos]=key;self.refresh(pos)

    def part_choices(self,event=None):
        if self.category.current()<0:return
        cat=self.categories[self.category.current()]
        self.part.configure(state='readonly',values=[f"{i:04X} · {r['source']:04X} · {r['name'] or '(unnamed)'}" for i,r in enumerate(self.rows[str(cat)])])
        if self.rows[str(cat)]:self.part.current(0)
        if event is not None:self.preview_candidate('add')

    def add(self):
        if self.category.current()<0 or self.part.current()<0:return
        key=(self.categories[self.category.current()],self.part.current())
        self.chain.append(key);self.dependents[key]=True;self.refresh(len(self.chain)-1)

    def remove(self):
        pos=self.index()
        if pos:self.chain.pop(pos);self.refresh(pos-1)

    def move(self,amount):
        pos=self.index()
        if pos is None or pos==0 or not 1<=pos+amount<len(self.chain):return
        self.chain[pos],self.chain[pos+amount]=self.chain[pos+amount],self.chain[pos];self.refresh(pos+amount)

    def recommend(self):
        self.chain=details.recommended_chain_order(self.chain);self.refresh()

    def find_matching(self):
        from koctool.model.part_named_chains import matching
        chain=matching(self.rows,self.root)
        if len(chain)<2:
            self.message.configure(text='No unambiguous matching garment parts were found. Choose linked parts manually.');return
        self.chain=chain
        for key in chain:self.dependents.setdefault(key,key!=self.root)
        self.refresh()

    def current_outfit(self):
        existing={c for c,i in self.chain}
        for cat in details.LINK_CATEGORIES:
            index=self.parent.e.selection.choices.get(cat)
            if cat not in existing and index is not None and 0<=index<len(self.rows[str(cat)]):
                key=(cat,index);self.chain.append(key);self.dependents[key]=True
        self.recommend()

    def change_dependency(self):
        pos=self.index()
        if pos is not None:self.dependents[self.chain[pos]]=self.dependent.get();self.refresh(pos)

    def values(self):
        return details.chain_values(self.c,self.rows,self.chain,[self.dependents[key] for key in self.chain])

    def validate(self):
        try:
            values=self.values()
            pending=dict(self.parent.layout.drafts);pending.update(self.parent.values());pending.update(values)
            self.c.edited_many(pending,restore=self.parent.restore_fields(pending))
            incoming=[];members=set(self.chain)
            for cat in details.LINK_CATEGORIES:
                for index,row in enumerate(self.rows[str(cat)]):
                    if (cat,index) not in members and (details.link_target(row['link_category']),row['link_index']) in members:
                        incoming.append(f"{details.LINK_CATEGORIES[cat]} {row['source']:04X}")
            from koctool.model.part_availability import refs
            common=0xFFFF
            for cat,index in self.chain:
                mr,_=refs(self.c,cat,index)
                mask=pending.get(mr,self.c.read(mr));common &= mask
                pos=self.chain.index((cat,index))
                self.tree.set(str(pos),'mask',f'{mask:04X}')
            text=(f'Links are valid. Shared body shapes: {common:04X}. ' if common else
                  'The linked parts have no shared body shape. Review their compatibility or choose a different linked part. ')
            text+='Hidden and game-unlock settings still apply separately to each part.'
            if incoming:text+=' Other parts link into this chain: '+', '.join(incoming[:8])+('…' if len(incoming)>8 else '')+'. Changes to shared links also affect them.'
            self.message.configure(text=text,foreground='');self.apply_button.state(['!disabled']);return values
        except (ValueError,IndexError) as exc:
            self.message.configure(text=str(exc),foreground=ERROR_FOREGROUND);self.apply_button.state(['disabled']);return None

    def apply(self):
        values=self.validate()
        if values is None:return
        self.stage(values)
        if not self.embedded:self.close()

    def stage(self,values):
        parent=self.parent;parent.chain_preview.clear();parent.chain_drafts={**self.base_drafts,**values}
        # Synchronize the single-link fields with the new first edge.
        code=values[parent.ref('link_category')];index=values[parent.ref('link_index')];cat=details.link_target(code)
        parent.link_enabled.set(cat is not None);parent.link_dependent.set(code<-1)
        if cat is not None:
            parent.link_category.current(parent.link_categories.index(cat));parent.update_link_parts(index)
        parent.links_changed()

    def close(self):
        if self.closed:return
        self.closed=True;self.dependent=None;self.window._part_chain=None;self.window.destroy()
        self.parent.chain_preview.clear()
        if not self.embedded and not self.parent.closed:self.parent.window.grab_set()
