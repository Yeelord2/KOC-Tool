"""Create a catalogue row and private assets as one reversible transaction."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ERROR_FOREGROUND
import copy
import tkinter as tk
from tkinter import ttk
from koctool.model.part_additions import clone_record
from koctool.model.expanded_assets import allocate_set,annotate_heads


class AddPartDialog:
    def __init__(self,panel):
        self.panel=panel;self.layout=panel.layout;self.e=panel.e;self.cat=panel.cat
        index=panel.index()
        if index is None or self.cat is None or self.e.busy:return
        from koctool.model.head_order import identities
        identity=identities(self.e.assets.category(self.cat))[index] if self.cat in (0,15) else None
        if not self.layout.flush():return
        self.index=identities(self.e.assets.category(self.cat)).index(identity) if identity is not None else index
        self.closed=False;self.working=False
        row=self.e.assets.category(self.cat)[self.index]
        w=self.window=tk.Toplevel(self.e.window);w.withdraw();w.title('Add Part Record');w.transient(self.e.window);w.geometry('660x320');w.minsize(600,300)
        w._add_part=self
        w.resizable(True,False)
        window_header(w,'Add Part Record')
        form=ttk.Frame(w,padding=12);form.pack(fill='both',expand=True);form.columnconfigure(1,weight=1)
        ttk.Label(form,text=f"Based on {row['source']:04X} · {row['name']}",wraplength=610).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,12))
        ttk.Label(form,text='New name').grid(row=1,column=0,sticky='w',padx=(0,10))
        self.name=tk.StringVar(w,'New '+row['name']);ttk.Entry(form,textvariable=self.name).grid(row=1,column=1,sticky='ew')
        self.private=tk.BooleanVar(w,self.cat in (0,15,*range(6,15),17,19))
        modern=self.layout.catalogue.modern
        shape=(row['link_index'] if modern else row['model']) if self.cat==17 else None
        if self.cat==17 and shape in (0,2) or self.cat==19 and row['source']==0:self.private.set(False)
        self.private_check=ttk.Checkbutton(form,text='Create a separate texture set',variable=self.private)
        self.private_check.grid(row=2,column=0,columnspan=2,sticky='w',pady=10)
        if self.cat in (0,15):self.private_check.configure(text='Create separate head models and textures');self.private_check.state(['disabled'])
        elif self.cat not in (*range(6,15),17,19) or self.cat==17 and shape in (0,2) or self.cat==19 and row['source']==0:self.private_check.state(['disabled'])
        self.open_import=tk.BooleanVar(w,self.cat in (0,15))
        ttk.Checkbutton(form,text='Open the KOC importer after adding',variable=self.open_import).grid(row=3,column=0,columnspan=2,sticky='w')
        if self.cat in (0,15):
            text='Adds matching Match and Entrance records, with all twelve fitted models. Import replaces only the new head.'
        elif self.cat==19:
            text=('Select a belt design rather than None to create a separate texture set.' if row['source']==0 else
                  'Reuses the selected belt’s fitted models. A separate texture set gives the new belt its own editable design; leave it unchecked to share the existing textures. New belt sets use IDs 0020–0040.')
        elif self.private_check.instate(['disabled']):
            text='This category currently supports new records using an existing texture set. Separate texture allocation is not available for this selection.'
        else:
            text='Uses the existing body models. A separate texture set gives this part its own editable textures. Without a separate set, it shares the selected part’s assets.'
        ttk.Label(form,text=text,wraplength=610,justify='left').grid(row=4,column=0,columnspan=2,sticky='w',pady=10)
        self.error=ttk.Label(form,foreground=ERROR_FOREGROUND,wraplength=610);self.error.grid(row=5,column=0,columnspan=2,sticky='w')
        _,buttons=dialog_actions(w,primary=('Add Record',self.add),cancel=('Cancel',self.close))
        self.add_button=buttons['Add Record']
        w.bind('<Escape>',lambda event:self.close())
        w.protocol('WM_DELETE_WINDOW',self.close)
        from koctool.ui.windows import show_centered
        show_centered(w);w.grab_set()

    def add(self):
        if self.working:return
        name=self.name.get();private=self.private.get();open_import=self.open_import.get()
        try:
            from koctool.model.part_additions import append_record
            if self.layout.catalogue.modern:append_record(self.e.assets.text.data,self.cat,clone_record(self.layout.catalogue,self.cat,self.index),name)
            else:
                from koctool.model.part_additions import append_legacy
                append_legacy(self.e.assets.text.data,self.e.assets.text.header,self.cat,clone_record(self.layout.catalogue,self.cat,self.index),name)
        except (ValueError,UnicodeError) as exc:self.error.configure(text=str(exc));return
        self.working=True;self.e.busy=True;self.e._pending_change=True;self.add_button.state(['disabled'])
        self.e._start_import_progress('Creating and checking the new part…')
        a=self.e.assets;c=self.layout.catalogue;token=self.e._project_token();cat=self.cat;index=self.index
        def work():
            from koctool.model.part_preview import preview_selection
            candidate,source,changes,plan,exe=allocate_set(a,cat,index) if private else (copy.copy(a),a.category(cat)[index]['source'],None,None,a.executable)
            records=[(cat,clone_record(c,cat,index,source),name)]
            if cat in (0,15):
                other=15 if cat==0 else 0
                match=next((i for i,r in enumerate(a.category(other)) if r['source']==a.category(cat)[index]['source']),None)
                records.append((other,clone_record(c,other,match,source) if match is not None else records[0][1],name))
            if not c.modern and cat in (0,15):
                import struct
                linked=[]
                for kind,raw,label in records:
                    raw=bytearray(raw)
                    struct.pack_into('<I',raw,32,len(a.category(0)) if kind==15 else 0xFFFFFFFF)
                    linked.append((kind,bytes(raw),label))
                records=linked
            text_changes,text_plan,unused=c.stage_many({},add_records=records)
            candidate.text=copy.copy(a.text);candidate.text.install(text_changes);annotate_heads(candidate)
            new_index=len(a.category(cat))
            state=preview_selection(candidate,self.e.selection,cat,new_index)
            result=candidate.prepare(state)
            return candidate,changes,plan,exe,text_changes,text_plan,new_index,result
        def finish():
            self.working=False;self.e.busy=False;self.e._pending_change=False;self.e._finish_import_progress()
            if not self.closed:self.add_button.state(['!disabled'])
        def failed(exc):
            finish()
            if not self.closed:self.error.configure(text=str(exc))
        def ready(value):
            finish()
            if self.closed:return
            if token!=self.e._project_token() or self.e.app.current_iso_path!=self.e.project_iso:
                self.error.configure(text='The project changed while adding the part. Reopen this window.');return
            candidate,changes,plan,exe,text_changes,text_plan,new_index,result=value
            from koctool.projects.project_replacements import ArchiveEdit
            from koctool.projects.file_replacement import FileReplacement
            updates=[(a.text,text_changes,text_plan)]
            if changes is not None:updates.append((a,changes,plan))
            for owner,values,built in updates:self.e.memory_session.begin(owner.iso_key)
            if exe!=a.executable:self.e.memory_session.begin(a.executable_key)
            if exe!=a.executable:
                self.e.app.replaced_files[a.executable_key]=FileReplacement(exe);a.executable=exe;a.palette_engine.exe=exe
                self.e.memory_session.changed(a.executable_key)
            for owner,values,built in updates:
                self.e.app.archive_edits[owner.iso_key]=ArchiveEdit(owner.document,values,owner.game,None,owner.baseline)
                self.e.app.replaced_files[owner.iso_key]=built;owner.install(values);self.e.memory_session.changed(owner.iso_key)
            annotate_heads(a)
            self.e.snapshot=self.e._project_token();self.layout.head_order.load();self.layout.refresh()
            if hasattr(self.panel,'query'):self.panel.query.set('')
            if self.panel.availability:self.panel.availability.filter.set('All')
            self.panel.refresh(new_index);self.close();self.panel.selected();self.layout.queue_buttons()
            self.e.status.set('New part added. Save Changes keeps it in the project; save the project to keep it on disk.')
            if open_import:self.layout.import_part(cat,new_index,True)
        self.e.jobs.submit(work,ready,failed)

    def close(self):
        if self.closed:return
        self.closed=True
        for key,value in tuple(vars(self).items()):
            if isinstance(value,tk.Variable):setattr(self,key,None)
        self.window._add_part=None;self.window.destroy()
