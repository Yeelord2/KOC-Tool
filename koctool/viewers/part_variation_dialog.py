"""Review and stage individual model fittings and their allocated pictures."""
from koctool.ui.window_layout import window_header, dialog_actions
from pathlib import Path
from threading import Event
import tkinter as tk
from tkinter import ttk,filedialog
from koctool.ui.jobs import BackgroundJobs
from koctool.ui.loading import EditorLoading
from koctool.viewers.EditModeViewer import PartViewport
from koctool.viewers.part_import_layout import TextureStrip
from koctool.model.part_variations import variations


class PartVariationDialog(EditorLoading):
    def __init__(self,e):
        self.e=e;self.porter=hasattr(e,'target');self.assets=e.target.assets if self.porter else e.assets
        self.result=e.target_result if self.porter else e.result
        if not self.result or e.busy:return
        if self.result.get('unavailable') or self.result.get('entry') is None:
            e.status.set('Choose a part with a model and textures first.');return
        self.token=e._project_token();self.closed=False;self.busy=False;self.serial=0;self.cancelled=Event()
        from koctool.model.wrestler_import import snapshot
        self.candidate=snapshot(self.assets);self.pending={};self.plan=None;self.previews={}
        self.rows=variations(self.assets,self.result)
        w=self.window=tk.Toplevel(e.window);w.withdraw();w.title('Import Models and Textures');w.geometry('1380x830');w.minsize(950,620)
        self.jobs=BackgroundJobs(w)
        window_header(w,'Model Variations')
        ttk.Label(w,text='Choose a variation to preview and replace it. Changes are kept together when you press Apply.').pack(anchor='w',padx=12)
        from koctool.ui.status_bar import StatusBar
        self.status=tk.StringVar(w,'');StatusBar(w,textvariable=self.status).pack(fill='x')
        _,buttons=dialog_actions(w,primary=('Apply',self.apply),cancel=('Cancel',self.close))
        self.apply_button=buttons['Apply'];self.apply_button.state(['disabled'])
        body=ttk.Frame(w,padding=10);body.pack(fill='both',expand=True);body.rowconfigure(0,weight=1)
        body.columnconfigure(1,weight=1);body.columnconfigure(2,weight=1)
        left=ttk.Frame(body);left.grid(row=0,column=0,sticky='nsew',padx=(0,8));left.rowconfigure(0,weight=1)
        self.tree=ttk.Treeview(left,columns=('fit','replacement'),show='headings',height=20,selectmode='browse')
        self.tree.heading('fit',text='Model variation');self.tree.heading('replacement',text='Replacement')
        self.tree.column('fit',width=230);self.tree.column('replacement',width=110);self.tree.grid(row=0,column=0,sticky='nsew')
        bar=ttk.Scrollbar(left,command=self.tree.yview);bar.grid(row=0,column=1,sticky='ns');self.tree.configure(yscrollcommand=bar.set)
        for i,(number,label,state) in enumerate(self.rows):self.tree.insert('','end',iid=str(i),values=(label,'Original'))
        self.tree.bind('<<TreeviewSelect>>',self.select)
        actions=ttk.Frame(left);actions.grid(row=1,column=0,columnspan=2,sticky='ew',pady=8)
        self.buttons=[]
        for title,command in (('Replace Model...',self.replace_model),('Export Model...',self.export_model),('Reset Variation',self.reset_model)):
            b=ttk.Button(actions,text=title,command=command);b.pack(fill='x',pady=3);self.buttons.append(b)
        ttk.Label(left,text='OBJ / FBX: edit an exported KOC template, preserving its model parts, vertices and materials.',wraplength=310).grid(row=2,column=0,sticky='w',pady=6)
        self.viewers={};self.strips={}
        for col,side in ((1,'Original'),(2,'Replacement')):
            host=ttk.LabelFrame(body,text=side,padding=6);host.grid(row=0,column=col,sticky='nsew',padx=4)
            model=ttk.Frame(host);model.pack(fill='both',expand=True)
            self.viewers[side]=PartViewport(model,ttk.Frame(host),isolated=True)
            self.viewers[side].viewport_container.configure(height=240,width=280)
            self.strips[side]=TextureStrip(host)
            if side=='Replacement':
                tex=ttk.Frame(host);tex.pack(fill='x',pady=5)
                self.picture=ttk.Combobox(tex,state='readonly',width=20);self.picture.pack(side='left',fill='x',expand=True)
                def pick_picture(event=None):
                    strip=self.strips['Replacement'];strip.active=self.picture.current();strip.highlight()
                self.picture.bind('<<ComboboxSelected>>',pick_picture)
                strip=self.strips['Replacement']
                def pick_thumbnail(event):
                    strip.select(event)
                    if strip.cards:self.picture.current(strip.active)
                strip.canvas.bind('<Button-1>',pick_thumbnail)
                b=ttk.Button(tex,text='Import Texture...',command=self.replace_texture);b.pack(side='right',padx=4);self.buttons.append(b)
                b=ttk.Button(tex,text='Export PNG...',command=self.export_texture);b.pack(side='right');self.buttons.append(b)
        w.protocol('WM_DELETE_WINDOW',self.close)
        from koctool.ui.windows import show_centered
        show_centered(w)
        if self.rows:self.tree.selection_set('0')

    def selected(self):
        selected=self.tree.selection()
        return self.rows[int(selected[0])] if selected else None

    def set_busy(self,busy):
        self.busy=busy
        if busy:self._start_loading_progress('Model variations',title='Processing Models and Textures')
        else:self._finish_loading_progress()
        for button in self.buttons:button.state(['disabled' if busy else '!disabled'])
        self.apply_button.state(['!disabled' if self.pending and not busy else 'disabled'])

    def select(self,event=None):
        row=self.selected()
        if not row:return
        self.cancelled.set();self.cancelled=cancelled=Event();self.serial+=1;serial=self.serial
        self.set_busy(True);self.status.set('')
        candidate=self.candidate
        def work():
            return self.assets.prepare(row[2],cancelled),candidate.prepare(row[2],cancelled)
        def ready(results):
            if self.closed or serial!=self.serial:return
            self.set_busy(False)
            for side,result in zip(self.viewers,results):
                if result is None:return
                slots=result.get('part_slots')
                if slots is not None and not result.get('prop_preview'):result=dict(result,cards=[c for c in result['cards'] if c.get('slot') in slots])
                self.previews[side]=result;self.viewers[side].show_result(result,False,preserve_view=True);self.strips[side].show(result)
            self.cards=self.previews['Replacement']['cards']
            self.picture.configure(values=[f"file{c['file_id']} / Picture {c['picture']+1}" for c in self.cards])
            if self.cards:self.picture.current(0)
            else:self.picture.set('')
            self.status.set(f'{len(self.rows)} model variations. {len(self.pending)} replacement files staged.'+ (' Body models are shared by parts using the same body shape.' if self.result['state'].active in range(6,15) else ''))
        self.jobs.submit(work,ready,lambda error:self.fail(error) if serial==self.serial else None)

    def fail(self,error):
        if self.closed:return
        self.set_busy(False);self.status.set(str(error))

    def stage(self,number,path,picture=None):
        if self.busy:return
        self.set_busy(True);self.status.set('Converting and checking replacement...')
        from koctool.model.wrestler_import import snapshot
        candidate=snapshot(self.candidate)
        def ready(value):
            if self.closed:return
            changes,self.plan=value;candidate.install(changes);self.candidate=candidate;self.pending[number]=str(path)
            for i,(n,label,_) in enumerate(self.rows):
                if n==number:self.tree.set(str(i),'replacement',Path(path).name)
            self.set_busy(False);self.select()
        self.jobs.submit(lambda:candidate.stage(number,path,picture=picture),ready,self.fail)

    def replace_model(self):
        row=self.selected()
        if not row or self.busy:return
        path=filedialog.askopenfilename(parent=self.window,title='Replace this model variation',filetypes=[('Model','*.mdl *.obj *.fbx'),('All files','*.*')])
        if path:self.stage(row[0],path)

    def replace_texture(self):
        i=self.picture.current()
        if self.busy or i<0:return
        card=self.cards[i]
        path=filedialog.askopenfilename(parent=self.window,title='Replace selected texture picture',filetypes=[('Texture / image','*.tm2 *.png *.bmp *.tga *.jpg *.jpeg')])
        if path:self.stage(card['file_id'],path,card['picture'])

    def export_model(self):
        row=self.selected()
        if not row or self.busy:return
        path=filedialog.asksaveasfilename(parent=self.window,title='Export selected variation',initialfile=f'file{row[0]}.obj',defaultextension='.obj',filetypes=[('OBJ','*.obj'),('FBX','*.fbx'),('Native model','*.mdl')])
        if not path:return
        self.set_busy(True)
        def work():
            from koctool.model.model_exchange import convert_mesh_bytes
            raw=self.candidate.read_file(row[0]);ext=Path(path).suffix.lower()
            Path(path).write_bytes(raw if ext=='.mdl' else convert_mesh_bytes(raw,'mdl',ext.lstrip('.')))
        def ready(_):self.set_busy(False);self.status.set('Exported '+Path(path).name)
        self.jobs.submit(work,ready,self.fail)

    def export_texture(self):
        i=self.picture.current()
        if self.busy or i<0:return
        path=filedialog.asksaveasfilename(parent=self.window,title='Export texture picture',defaultextension='.png',filetypes=[('PNG','*.png')])
        if path:self.cards[i]['image'].save(path)

    def reset_model(self):
        row=self.selected()
        if self.busy or not row or row[0] not in self.pending:return
        number=row[0];changes=dict(self.candidate.replacements)
        if number-1 in self.assets.replacements:changes[number-1]=self.assets.replacements[number-1]
        else:changes.pop(number-1,None)
        self.candidate.install(changes);self.pending.pop(number)
        self.tree.set(self.tree.selection()[0],'replacement','Original');self.select()

    def apply(self):
        e=self.e
        if self.busy or not self.pending:return
        if e.busy or e._project_token()!=self.token or e.project_iso!=e.app.current_iso_path:
            self.fail(ValueError('The project changed. Reopen this window before applying.'));return
        from koctool.archive.archive_injection import build_archive
        self.set_busy(True);e.busy=True;e._pending_change=True
        def ready(plan):
            e.busy=False;e._pending_change=False
            if self.closed:return
            if e._project_token()!=self.token:self.fail(ValueError('The project changed. No replacements were applied.'));return
            from koctool.projects.project_replacements import ArchiveEdit
            key=self.assets.iso_key;changes=self.candidate.replacements;e.memory_session.begin(key)
            if hasattr(e,'part_layout'):
                state=self.result['state'];e.part_layout.record_assets(('part',state.active,state.choices.get(state.active)),key,self.assets.replacements,changes)
            e.app.archive_edits[key]=ArchiveEdit(self.assets.document,changes,self.assets.game,None,self.assets.baseline)
            e.app.replaced_files[key]=plan;self.assets.install(changes);e.memory_session.changed(key)
            if self.porter:e._import_completed('Models and textures imported.')
            else:e.snapshot=e._project_token();e._request_frame()
            self.set_busy(False);self.close()
        def failed(error):e.busy=False;e._pending_change=False;self.fail(error)
        self.jobs.submit(lambda:build_archive(self.assets.document,self.candidate.replacements,self.assets.game),ready,failed)

    def close(self):
        if self.closed or self.busy and getattr(self.e,'_pending_change',False):return
        self._finish_loading_progress()
        self.closed=True;self.cancelled.set();self.jobs.close()
        for viewer in self.viewers.values():viewer.dispose()
        self.window.destroy();self.status=None
