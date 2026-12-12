"""Complete native part-ID lists with optional catalogue filters."""
import tkinter as tk
from tkinter import ttk,simpledialog
from koctool.model import part_availability as availability
from koctool.model.part_details import detail_refs
from koctool.viewers.part_text_rows import CatalogueRow, CatalogueGroup
from koctool.viewers.part_availability_controls import PartAvailability

PART_SECTIONS = (
    ('BODY',((1,'Stance'),(2,'Body Type'),(3,'Body Size'),(4,'Body Shape'))),
    ('SUNGLASSES',((5,'Match'),(18,'Entrance'))),
    ('CHEST',((6,'Chest'),)),('RIGHT ELBOW',((7,'Right Elbow'),)),
    ('LEFT ELBOW',((8,'Left Elbow'),)),('RIGHT WRIST',((9,'Right Wrist'),)),
    ('LEFT WRIST',((10,'Left Wrist'),)),('LOWER BODY',((11,'Lower Body'),)),
    ('RIGHT KNEE',((12,'Right Knee'),)),('LEFT KNEE',((13,'Left Knee'),)),
    ('BOOTS',((14,'Boots'),)),('ENTRANCE SHAPES',((16,'Entrance Shapes'),)),
    ('ENTRANCE ATTIRE',((17,'Entrance Attire'),)),('BELTS',((19,'Belts'),)),
    ('ACCESSORIES',((20,'Accessories'),)),('AUDIO',((21,'Introductory Speech'),)),
    ('ENTRANCE THEMES',((22,'Entrance Themes'),)),('ENTRANCE CALLS',((23,'Entrance Calls'),)),
    ('RING ANNOUNCEMENTS',((24,'Ring Announcements'),)),
)

def part_sections(modern):
    if modern:return PART_SECTIONS
    return (PART_SECTIONS[0],('SUNGLASSES',((5,'Match'),)))+PART_SECTIONS[2:13]+(
        ('BELTS AND ACCESSORIES',((18,'Belts and Accessories'),)),
        ('AUDIO',((19,'Introductory Speech'),)),('ENTRANCE THEMES',((20,'Entrance Themes'),)),
        ('ENTRANCE CALLS',((21,'Entrance Calls'),)),('RING ANNOUNCEMENTS',((22,'Ring Announcements'),)))

class PartListPanel:
    def __init__(self,layout,parent,entries):
        self.layout=layout;self.e=layout.e;self.entries=entries;self.cat=entries[0][0];self.loading=False
        self.parent=parent;self.editor=None;self.editing=None;self.sound_selection=None
        self.tabs=ttk.Notebook(parent);self.tabs.pack(fill='x')
        for cat,title in entries:self.tabs.add(ttk.Frame(self.tabs),text=title.upper())
        self.tabs.bind('<<NotebookTabChanged>>',self.tab_changed)
        ttk.Label(parent,text='All entries, including disabled and duplicate parts. Initially sorted by native part ID. Click a heading to sort.\n'
            'Double-click Editable Text to rename. Click Enabled to toggle; double-click ID, Part, Category or Flag Masks for details. ▣ = Game unlock.',wraplength=800).pack(fill='x',padx=8,pady=8)
        search=ttk.Frame(parent);search.pack(fill='x',padx=8,pady=(0,8))
        ttk.Label(search,text='Search').pack(side='left',padx=(0,6))
        self.query=tk.StringVar(parent,'');entry=ttk.Entry(search,textvariable=self.query);entry.pack(side='left',fill='x',expand=True)
        entry.bind('<KeyRelease>',lambda event:self.refresh())
        filters=ttk.Frame(parent);filters.pack(fill='x',padx=8,pady=(0,8))
        from koctool.viewers.part_catalogue_filters import PartCatalogueFilters
        self.catalogue_filters=PartCatalogueFilters(self,filters)
        frame=ttk.Frame(parent);frame.pack(fill='both',expand=True,padx=8)
        frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
        self.tree=ttk.Treeview(frame,columns=('id','name','new','category','enabled','flags'),displaycolumns=('id','name','new','category','enabled','flags'),show='headings',selectmode='browse')
        for key,title,width in (('id','Part ID (hex)',95),('name','Part',220),('new','Editable Text',220),('category','Category',150),('enabled','Enabled',72),('flags','Flag Masks',260)):
            self.tree.heading(key,text=title);self.tree.column(key,width=width,minwidth=50,stretch=key=='flags',anchor='center' if key in ('id','enabled') else 'w')
        from koctool.ui.tree_sort import TreeColumnSort
        self.table_sort=TreeColumnSort(self.tree,default='id',hex_columns=('id',))
        self.tree.grid(row=0,column=0,sticky='nsew')
        y=ttk.Scrollbar(frame,orient='vertical',command=self.tree.yview);y.grid(row=0,column=1,sticky='ns')
        x=ttk.Scrollbar(frame,orient='horizontal',command=self.tree.xview);x.grid(row=1,column=0,sticky='ew')
        self.tree.configure(yscrollcommand=y.set,xscrollcommand=x.set)
        self.tree.bind('<<TreeviewSelect>>',self.selected)
        self.tree.bind('<Configure>',lambda event:self.size_columns(),add='+')
        self.tree.bind('<Double-1>',self.edit_cell,add='+')
        self.tree.bind('<F2>',lambda event:self.start_edit())
        self.availability=PartAvailability(self)
        self.availability.create_filter(search)
        actions=ttk.Frame(parent);actions.pack(fill='x',padx=8,pady=8)
        self.name_button=ttk.Button(actions,text='Edit Name',command=self.rename);self.name_button.pack(side='left')
        from koctool.ui.table_context_menu import register
        register(self.tree,self.paste_name,lambda iid,key:key=='new' and self.cat is not None and not self.e.busy)
        self.import_button=ttk.Button(actions,text='Import…',command=self.import_item);self.import_button.pack(side='left',padx=6)
        self.play_button=ttk.Button(actions,text='Play',command=self.play);self.play_button.pack(side='left')
        ttk.Button(actions,text='Part Details…',command=self.availability.edit_selected).pack(side='right',padx=6)
        ttk.Button(actions,text='Reset Selected',command=self.reset_selected).pack(side='right')
        from koctool.model.part_additions import ADDABLE
        if self.cat in ADDABLE:
            ttk.Button(actions,text='Add Record…',command=self.add_record).pack(side='left',padx=6)
        self.delete_button=ttk.Button(actions,text='Delete Record',command=self.delete_record);self.delete_button.pack(side='left',padx=6);self.delete_button.state(['disabled'])
        self.count=ttk.Label(parent);self.count.pack(fill='x',padx=8,pady=(0,8))
        self.detail=ttk.Label(parent,wraplength=800);self.detail.pack(fill='x',padx=8,pady=(0,8))
        parent.bind('<Map>',lambda event:self.activate() if event.widget is parent else None,add='+')

    def index(self):
        selected=self.tree.selection();return int(selected[0]) if selected else None

    def tab_changed(self,event=None):
        self.layout.stop_audio();self.cat=self.entries[self.tabs.index(self.tabs.select())][0]
        self.query.set('');self.refresh();self.selected()

    def activate(self):self.refresh();self.selected()

    def category_name(self,index,row):
        if not self.layout.catalogue.modern:
            group=self.e.assets.text.browse_group(self.cat,index,row)
            if group and group[1]:return group[1]
        menus=self.e.assets.text.menus.get(9 if self.cat==10 else self.cat,())
        if self.cat==17:
            shapes=self.e.assets.category(16);n=row['link_index'] if self.layout.catalogue.modern else row['model']
            return shapes[n]['name'] if 0<=n<len(shapes) else f'Shape {n}'
        if len(menus)>1 and row['subgroup']<len(menus):return menus[row['subgroup']]['name']
        return dict(self.entries)[self.cat]

    def refresh(self,selected=None):
        if not self.parent.winfo_ismapped():return
        self.finish_edit()
        if selected is None:selected=self.index()
        self.availability.refresh_filter()
        self.loading=True
        try:
            self.tree.delete(*self.tree.get_children());rows=self.e.assets.category(self.cat)
            from koctool.model.part_details import ref as detail_ref
            records=[]
            for index,entry in enumerate(rows):
                row=dict(entry)
                for field in ('source','subgroup','link_index'):
                    row[field]=self.layout.drafts.get(detail_ref(self.layout.catalogue,self.cat,index,field),row[field])
                records.append((index,row,self.category_name(index,row)))
            self.catalogue_filters.update(records)
            needle=self.query.get().strip().casefold();visible=[]
            for index,row,category in sorted(records,key=lambda item:(item[1]['source'],item[0])):
                if not self.catalogue_filters.matches(index):continue
                ref=self.layout.catalogue.part(self.cat,index);name=self.layout.drafts.get(ref,row['name']) or '(unnamed)'
                original=self.layout.catalogue.default(ref) or '(unnamed)'
                if needle and needle not in name.casefold() and needle not in f"{row['source']&0xFFFF:04x}":continue
                if not self.availability.matches(index):continue
                visible.append(index)
                self.tree.insert('','end',iid=str(index),values=(f"{row['source']&0xFFFF:04X}",original,name,category,*self.availability.cells(index)),tags=self.availability.tags(index))
            self.table_sort.apply()
            if visible:
                visible=[int(i) for i in self.tree.get_children()]
                selected=selected if selected in visible else visible[0]
                self.tree.selection_set(str(selected));self.tree.focus(str(selected));self.tree.see(str(selected))
            self.count.configure(text=f'{len(visible)} of {len(rows)} entries · IDs are zero-based hex; entries sharing an ID remain separate.')
        finally:self.loading=False
        self.layout.queue_buttons()

    def selected(self,event=None):
        if self.loading or not self.parent.winfo_ismapped():return
        index=self.index()
        from koctool.model.expanded_assets import is_added
        self.delete_button.state(['!disabled' if index is not None and is_added(self.e.assets,self.cat,index) and not self.e.busy else 'disabled'])
        if index is None:
            self.play_button.state(['disabled']);self.import_button.state(['disabled'])
            self.layout.show_model(False);self.detail.configure(text='No entries match the current filters.');return
        if self.sound_selection!=(self.cat,index):self.layout.stop_audio();self.sound_selection=(self.cat,index)
        row=self.e.assets.category(self.cat)[index]
        sound=self.cat>=(21 if self.layout.catalogue.modern else 19)
        self.play_button.state(['!disabled' if sound and row['source']&0xFFFF!=65535 else 'disabled'])
        self.import_button.state(['!disabled' if self.cat not in ((1,18) if self.layout.catalogue.modern else (1,)) and row['source']&0xFFFF!=65535 else 'disabled'])
        self.detail.configure(text=('Calls 0136–014F: availability retained as requested.' if availability.protected(self.cat,row,self.layout.catalogue.modern) else
            ('Linked component: the owning garment and body shape still govern where it appears.' if row['link_category']<-1 else
             'Body-shape compatibility is kept independently of availability. Texture and model links are preserved.')))
        if sound or self.cat==18 and self.layout.catalogue.modern:self.layout.show_model(False)
        else:self.layout.preview_part(self.cat,index)

    def option(self,index):
        c=self.layout.catalogue
        if self.cat>=(21 if self.layout.catalogue.modern else 19):
            from koctool.model.wrestler_audio import catalogue_sound_id
            code=catalogue_sound_id(self.e.assets.profile,self.e.assets.category(self.cat)[index]['source'])
            return CatalogueGroup(f'entrance.{self.cat}',dict(self.entries)[self.cat],(),sound=f'entrance.{self.cat}'),CatalogueRow(c.part(self.cat,index),code=code)
        return CatalogueGroup(f'part.{self.cat}',dict(self.entries)[self.cat],(),part=self.cat),CatalogueRow(c.part(self.cat,index),code=index)

    def paste_name(self,iid,key,value):
        index=int(iid);c=self.layout.catalogue;ref=c.part(self.cat,index)
        c.edited(ref,value);self.layout.rename(ref,value);self.refresh(index)

    def size_columns(self):
        # Tk distributes an odd remainder across stretchable columns. Keep
        # both text columns exact and let the final flags column absorb it.
        fixed=sum(self.tree.column(c,'width') for c in ('id','category','enabled'))
        width=max(100,(self.tree.winfo_width()-fixed-260-4)//2)
        for key in ('name','new'):self.tree.column(key,width=width)
        self.tree.column('flags',width=max(260,self.tree.winfo_width()-fixed-2*width-4))
        if self.editor and self.editing is not None:
            box=self.tree.bbox(str(self.editing),'new')
            if box:self.editor.place(x=box[0],y=box[1],width=box[2],height=box[3])

    def edit_cell(self,event):
        if self.tree.identify_column(event.x)=='#3':
            index=self.tree.identify_row(event.y)
            if index:self.start_edit(int(index))
            return 'break'

    def start_edit(self,index=None):
        if index is None:index=self.index()
        if index is None or self.e.busy:return 'break'
        self.finish_edit();box=self.tree.bbox(str(index),'new')
        if not box:return 'break'
        self.editing=index;self.editor=ttk.Entry(self.tree)
        ref=self.layout.catalogue.part(self.cat,index)
        self.editor.insert(0,self.layout.drafts.get(ref,self.layout.catalogue.read(ref)))
        self.editor.place(x=box[0],y=box[1],width=box[2],height=box[3]);self.editor.focus_set();self.editor.selection_range(0,'end')
        self.editor.bind('<Return>',lambda event:self.finish_edit() or 'break')
        self.editor.bind('<Escape>',lambda event:self.finish_edit(False) or 'break')
        self.editor.bind('<FocusOut>',lambda event:self.finish_edit())
        return 'break'

    def finish_edit(self,apply=True):
        if not self.editor:return
        widget=self.editor;index=self.editing;self.editor=None;self.editing=None
        value=widget.get();widget.destroy()
        if apply:
            try:self.paste_name(str(index),'new',value)
            except (ValueError,UnicodeError) as exc:self.e._failed(exc)

    def rename(self):
        index=self.index()
        if index is None or self.e.busy:return
        c=self.layout.catalogue;ref=c.part(self.cat,index)
        value=simpledialog.askstring('Edit Part Name','Name',initialvalue=self.layout.drafts.get(ref,c.read(ref)),parent=self.e.window)
        if value is None:return
        try:
            c.edited(ref,value);self.layout.rename(ref,value);self.refresh(index)
        except (ValueError,UnicodeError) as exc:self.e._failed(exc)

    def add_record(self):
        if self.cat>=(21 if self.layout.catalogue.modern else 19):
            index=self.index()
            if index is None or self.e.busy:return
            group,row=self.option(index)
            from koctool.viewers.sound_add_dialog import AddSoundDialog
            return AddSoundDialog(self.layout,group.sound,row.code,self.layout.catalogue.read(row.ref),panel=self)
        from koctool.viewers.part_add_dialog import AddPartDialog
        return AddPartDialog(self)

    def delete_record(self):
        index=self.index();e=self.e
        if index is None or e.busy:return
        if not self.layout.flush():return
        token=e._project_token();cat=self.cat;c=self.layout.catalogue
        e.busy=True;e._pending_change=True;self.layout.stop_audio();self.delete_button.state(['disabled'])
        def work():
            from koctool.model.part_deletions import prepare
            return prepare(c,cat,index)
        def failed(exc):
            e.busy=False;e._pending_change=False;e._failed(exc);self.selected()
        def ready(value):
            e.busy=False;e._pending_change=False
            if e.closed:return
            if token!=e._project_token():return failed(ValueError('The project changed while deleting the record. Retry the deletion.'))
            changes,plan,maps=value;owner=e.assets.text
            from koctool.projects.project_replacements import ArchiveEdit
            from koctool.model.head_order import remap_feedback
            e.memory_session.begin(owner.iso_key)
            e.app.archive_edits[owner.iso_key]=ArchiveEdit(owner.document,changes,owner.game,None,owner.baseline)
            e.app.replaced_files[owner.iso_key]=plan;owner.install(changes);e.memory_session.changed(owner.iso_key)
            feedback=self.layout.row_changes
            def retained(ref):
                return not (ref.extra in maps and ref.kind.startswith('part') and ref.index not in maps[ref.extra])
            for attr in ('original_text','saved_text'):
                setattr(feedback,attr,{ref:v for ref,v in getattr(feedback,attr).items() if retained(ref)})
            for attr in ('assets','colours'):
                setattr(feedback,attr,{key:v for key,v in getattr(feedback,attr).items()
                    if not (len(key)==3 and key[0]=='part' and key[1] in maps and key[2] not in maps[key[1]])})
            remap_feedback(feedback,maps,{})
            e.selection.choices={category:(maps[category].get(row,0) if category in maps else row)
                for category,row in e.selection.choices.items()}
            e.snapshot=e._project_token();self.layout.head_order.load();self.layout.refresh()
            self.refresh(max(0,index-1));self.selected();self.layout.queue_buttons()
            e.status.set('Added record deleted. Save Changes keeps the deletion in the project.')
        e.jobs.submit(work,ready,failed)

    def import_item(self):
        index=self.index()
        if index is not None:self.layout.import_option(*self.option(index),self.import_button)

    def play(self):
        index=self.index()
        if index is not None and self.cat>=(21 if self.layout.catalogue.modern else 19):
            group,row=self.option(index);self.layout.play(group.sound,row.code,self.play_button)

    def reset_selected(self):
        index=self.index()
        if index is None:return
        group,row=self.option(index)
        if self.layout.reset_row(group,row,refresh=False):
            self.availability.reset(index);self.refresh(index)

    @property
    def can_reset(self):
        c=self.layout.catalogue
        return any(self.layout.drafts.get(ref,c.read(ref))!=c.default(ref)
                   for i in range(len(self.e.assets.category(self.cat))) for ref in detail_refs(c,self.cat,i) if ref.kind!='part')

    def reset_defaults(self):
        c=self.layout.catalogue
        for i in range(len(self.e.assets.category(self.cat))):
            if availability.protected(self.cat,self.e.assets.category(self.cat)[i],c.modern):continue
            for ref in detail_refs(c,self.cat,i):
                if ref.kind=='part':continue
                self.layout.remember_default(ref);value=c.default(ref);self.layout.restore_refs.add(ref)
                if c.read(ref)==value:self.layout.drafts.pop(ref,None)
                else:self.layout.drafts[ref]=value
        self.refresh();self.e.status.set('Part details in this list reset to the original ISO. Names and imported files are retained.')
