"""Review a whole wrestler's dependencies before installing one transaction."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ADAPT_FOREGROUND
import json
from dataclasses import asdict
from pathlib import Path
from queue import SimpleQueue,Empty
from threading import Event
import tkinter as tk
from tkinter import ttk,filedialog
from koctool.ui.jobs import BackgroundJobs
from koctool.ui.loading import EditorLoading
from koctool.ui.default_isos import load_default_isos,initial_import_source,validate_iso,show_default_isos
from koctool.iso.inventory_reader import GAMES
from koctool.model.edit_mode_assets import EditModeAssets
from koctool.model.wrestler_records import WrestlerRecords
from koctool.model.wrestler_import import Source,prepare,destination_promotions


class WrestlerImportDialog(EditorLoading):
    def __init__(self,editor,*,panel=None):
        self.e=editor;self.panel=panel;self.closed=False;self.busy=False;self.source=None;self.proposal=None
        if editor.busy or not editor.assets:return
        if not editor.flush_to_memory():return
        self.token=editor._project_token();self.target_assets=editor.assets
        self.cancelled=Event();self.messages=SimpleQueue();self.rows=[]
        self.window=w=tk.Toplevel(editor.window);w.withdraw();w.transient(editor.window)
        w.title('King of Colosseum Tool: Import Wrestler');w.minsize(1100,650)
        w._wrestler_import=self
        self.jobs=BackgroundJobs(w)
        from koctool.paths import APP_DIR
        self.config_file=getattr(editor.app,'config_file',str(APP_DIR/'KOCTool.ini'))
        self.paths=load_default_isos(self.config_file)
        if not self.paths.get(editor.assets.profile):self.paths[editor.assets.profile]=editor.project_iso
        self.serial=initial_import_source(editor.assets.profile,self.paths)
        top=window_header(w,'Import Wrestler')
        ttk.Label(top,text='Source Game').pack(side='left',padx=(20,6))
        self.game=ttk.Combobox(top,state='readonly',values=[g[1] for g in GAMES.values()],width=28)
        self.game.set(GAMES[self.serial][1]);self.game.pack(side='left');self.game.bind('<<ComboboxSelected>>',self.change_game)
        self.source_buttons=[]
        for label,command in (('Browse ISO...',lambda:self.change_game(browse=True)),('Browse Project...',self.change_project),('Default ISOs...',self.settings)):
            b=ttk.Button(top,text=label,command=command);b.pack(side='left',padx=4);self.source_buttons.append(b)
        select=ttk.LabelFrame(w,text='Wrestler and destination',padding=10);select.pack(fill='x',padx=12)
        select.columnconfigure(1,weight=1);select.columnconfigure(3,weight=1)
        ttk.Label(select,text='Source wrestler').grid(row=0,column=0,padx=(0,6))
        self.wrestler=ttk.Combobox(select,state='readonly',width=50);self.wrestler.grid(row=0,column=1,sticky='ew')
        self.wrestler.bind('<<ComboboxSelected>>',self.wrestler_changed)
        self.promotions=destination_promotions(editor.assets)
        ttk.Label(select,text='Destination promotion').grid(row=0,column=2,padx=(16,6))
        self.promotion=ttk.Combobox(select,state='readonly',values=[f'{s.id:04X} - {s.name}' for s in self.promotions],width=30)
        self.promotion.grid(row=0,column=3,sticky='ew');self.promotion.bind('<<ComboboxSelected>>',self.invalidate)
        if self.promotions:self.promotion.current(0)
        ttk.Label(w,text='Cross-game imports use the closest available behavior where engines differ. Review each adaptation and required asset before importing.',wraplength=1100).pack(fill='x',padx=12,pady=10)
        partial=ttk.Frame(w,padding=(12,0));partial.pack(fill='x')
        self.allow_partial=tk.BooleanVar(w,False)
        self.partial_button=ttk.Checkbutton(partial,text='Import supported content',variable=self.allow_partial,command=self.invalidate);self.partial_button.pack(side='left')
        self.starters=[r for r in WrestlerRecords(editor.assets).visible_rows if r.section=='Default appearances' and r.appearance.costume==1]
        ttk.Label(partial,text='Starter for unsupported fields').pack(side='left',padx=(18,6))
        self.starter=ttk.Combobox(partial,state='readonly',values=[f'{r.appearance.roster:04X} - {r.appearance.name}' for r in self.starters],width=40)
        self.starter.pack(side='left',fill='x',expand=True);self.starter.bind('<<ComboboxSelected>>',self.invalidate)
        if self.starters:self.starter.current(0)
        gameplay=ttk.Frame(w,padding=(12,6));gameplay.pack(fill='x')
        ttk.Label(gameplay,text='Source gameplay').pack(side='left',padx=(0,8))
        self.gameplay=ttk.Combobox(gameplay,state='disabled',values=('Stored bank 1','Stored bank 2'),width=24)
        self.gameplay.current(0);self.gameplay.pack(side='left');self.gameplay.bind('<<ComboboxSelected>>',self.invalidate)
        ttk.Label(gameplay,text='Red/Green: choose one stored bank to resolve differences in skills, moves and COM logic.').pack(side='left',padx=10)
        body=ttk.Frame(w,padding=(12,0));body.pack(fill='both',expand=True)
        self.panes=ttk.Panedwindow(body,orient='horizontal');self.panes.pack(fill='both',expand=True)
        table=ttk.Frame(self.panes);self.panes.add(table,weight=3)
        table.columnconfigure(0,weight=1);table.rowconfigure(0,weight=1)
        from koctool.viewers.wrestler_import_preview import WrestlerImportPreview
        self.preview=WrestlerImportPreview(w,self.panes);self.panes.add(self.preview.frame,weight=2)
        self.tree=ttk.Treeview(table,columns=('category','source','name','action','destination'),show='headings',selectmode='browse')
        for key,label,width in (('category','Content',130),('source','Source ID',80),('name','Name',265),('action','Action',90),('destination','Destination ID',100)):
            self.tree.heading(key,text=label);self.tree.column(key,width=width,stretch=key in ('category','name'),anchor='center' if key in ('source','destination','action') else 'w')
        self.tree.grid(row=0,column=0,sticky='nsew');bar=ttk.Scrollbar(table,command=self.tree.yview);bar.grid(row=0,column=1,sticky='ns');self.tree.configure(yscrollcommand=bar.set)
        horizontal=ttk.Scrollbar(table,orient='horizontal',command=self.tree.xview);horizontal.grid(row=1,column=0,sticky='ew');self.tree.configure(xscrollcommand=horizontal.set)
        self.tree.tag_configure('Blocked',foreground='#a02020');self.tree.tag_configure('Add',foreground='#285db0');self.tree.tag_configure('Skipped',foreground=ADAPT_FOREGROUND);self.tree.tag_configure('Fallback',foreground=ADAPT_FOREGROUND);self.tree.tag_configure('Adapt',foreground=ADAPT_FOREGROUND)
        self.tree.bind('<<TreeviewSelect>>',self.selected)
        from koctool.ui.tree_sort import TreeColumnSort
        self.sort=TreeColumnSort(self.tree,default='category',hex_columns=('source','destination'))
        from koctool.ui.status_bar import StatusBar
        self.status=tk.StringVar(w,'Choose a source wrestler.')
        self.status_bar=StatusBar(w,textvariable=self.status);self.status_bar.pack(fill='x')
        _,buttons=dialog_actions(w,primary=('Import Wrestler',self.install),cancel=('Close',self.close),
            secondary=(('Check Import',self.check),('Save Review...',self.export_review)))
        self.review=buttons['Check Import'];self.export=buttons['Save Review...'];self.import_button=buttons['Import Wrestler']
        for button in (self.review,self.export,self.import_button):button.state(['disabled'])
        detail_host=ttk.Frame(w,height=52,padding=(12,4));detail_host.pack(side='bottom',fill='x',before=body);detail_host.pack_propagate(False)
        self.detail=tk.StringVar(w,'')
        detail_label=ttk.Label(detail_host,textvariable=self.detail,wraplength=1050,justify='left',anchor='nw');detail_label.pack(fill='both',expand=True)
        detail_host.bind('<Configure>',lambda event:detail_label.configure(wraplength=max(1,event.width-24)))
        w.bind('<Escape>',lambda event:self.close())
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Destroy>',lambda event:self.dispose() if event.widget is w else None,add='+')
        from koctool.ui.windows import show_centered
        width=min(1440,w.winfo_screenwidth()-80);height=min(820,w.winfo_screenheight()-100)
        w.minsize(min(1100,width),min(600,height));w.geometry(f'{width}x{height}');show_centered(w)
        self.poll=w.after(100,self.poll_messages)
        if self.paths.get(self.serial):self.load_iso(self.paths[self.serial])

    def poll_messages(self):
        if self.closed:return
        try:
            while True:self.status.set(self.messages.get_nowait())
        except Empty:pass
        self.poll=self.window.after(100,self.poll_messages)

    def set_busy(self,value):
        self.busy=value
        for b in self.source_buttons:b.state(['disabled' if value else '!disabled'])
        self.partial_button.state(['disabled' if value else '!disabled'])
        for b in (self.game,self.wrestler,self.promotion,self.starter):b.configure(state='disabled' if value else 'readonly')
        self.gameplay.configure(state='readonly' if not value and self.source and self.source.assets.profile!='SLPM_656.02' else 'disabled')
        self.review.state(['!disabled' if not value and self.source and self.rows and self.promotions else 'disabled'])
        self.import_button.state(['!disabled' if not value and self.proposal and self.proposal.ready else 'disabled'])

    def invalidate(self,event=None):
        self.proposal=None;self.import_button.state(['disabled']);self.export.state(['disabled'])
        self.tree.delete(*self.tree.get_children());self.detail.set('');self.status.set('Check Import to review this wrestler.')
        self.gameplay.configure(state='readonly' if not self.busy and self.source and self.source.assets.profile!='SLPM_656.02' else 'disabled')

    def wrestler_changed(self,event=None):
        self.invalidate()
        index=self.wrestler.current()
        if self.source and 0<=index<len(self.rows):
            from koctool.model.wrestler_import import normal
            match=next((i for i,r in enumerate(self.starters) if normal(r.appearance.name)==normal(self.rows[index].appearance.name)),None)
            if match is not None:self.starter.current(match)
        if 0<=index<len(self.rows):self.preview.select_wrestler(self.rows[index])

    def failure(self,exc):
        if self.closed:return
        self._finish_loading_progress()
        self.set_busy(False);self.status.set(str(exc))
        if self.source is None:self.preview.clear('Source could not be loaded.')

    def loaded(self,source):
        if self.closed:return
        self.source=source;self.serial=source.assets.profile;self.game.set(GAMES[self.serial][1])
        records=WrestlerRecords(source.assets)
        self.rows=[r for r in records.visible_rows if r.appearance.costume==1]
        self.wrestler.configure(values=[f'{r.appearance.roster:04X} - {r.appearance.name} ({r.section})' for r in self.rows])
        self.preview.set_source(source.assets)
        if self.rows:self.wrestler.current(0)
        self.wrestler_changed();self.set_busy(False);self._finish_loading_progress();self.status.set('Source loaded. Check Import maps shared parameters, skills and named moves, and lists any remaining conversion requirements.' if (source.assets.profile=='SLPM_656.02') != (self.e.assets.profile=='SLPM_656.02') else 'Source loaded. Check Import prepares a review without changing the project.')

    def load_iso(self,path):
        self.preview.clear('Loading source...')
        self.invalidate();self.source=None;self.rows=[];self.wrestler.set('');self.set_busy(True)
        loading=self._start_loading_progress("Source wrestler archive",title="Loading Wrestlers")
        serial=self.serial
        def work():
            path2=validate_iso(path,serial)
            a=EditModeAssets.open(path2,include_presets=False,progress=loading.report)
            return Source(a,path2)
        self.jobs.submit(work,self.loaded,self.failure)

    def change_game(self,event=None,*,browse=False):
        if self.busy:return
        self.serial=next(s for s,g in GAMES.items() if g[1]==self.game.get());path=self.paths.get(self.serial,'')
        if browse or not path:path=filedialog.askopenfilename(parent=self.window,title=GAMES[self.serial][1],filetypes=[('ISO images','*.iso')])
        if path:self.paths[self.serial]=path;self.load_iso(path)
        elif self.source:self.serial=self.source.assets.profile;self.game.set(GAMES[self.serial][1])

    def settings(self):
        if self.busy:return
        w=show_default_isos(self.window,self.config_file);self.window.wait_window(w)
        self.paths.update(load_default_isos(self.config_file))

    def change_project(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.window,title='Import wrestler from project',filetypes=[('KOC projects','*.kocproj')])
        if not path:return
        try:
            project=Path(path);data=json.loads(project.read_text(encoding='utf-8'));iso=Path(data['source_iso'])
            if not iso.is_absolute():iso=project.parent/iso
            if not iso.is_file():
                choice=filedialog.askopenfilename(parent=self.window,title='Locate project source ISO',filetypes=[('ISO images','*.iso')])
                if not choice:return
                iso=Path(choice)
        except (OSError,ValueError,KeyError) as exc:self.failure(exc);return
        self.preview.clear('Loading source...')
        self.invalidate();self.source=None;self.rows=[];self.wrestler.set('');self.set_busy(True)
        loading=self._start_loading_progress("Source project",title="Loading Wrestlers")
        def work():
            from koctool.projects.project_replacements import load_project_assets
            files,edits,_=load_project_assets(path,data,source_iso=str(iso),progress=lambda m,p:loading.report(m,p*.1))
            return Source(EditModeAssets.open(str(iso),edits,files,include_presets=False,progress=lambda m,p:loading.report(m,10+p*.88)),str(iso),edits,files)
        self.jobs.submit(work,self.loaded,self.failure)

    def check(self):
        if self.busy or not self.source or self.wrestler.current()<0 or self.promotion.current()<0:return
        if not self.destination_valid():return
        self.invalidate();self.set_busy(True);self.cancelled=Event()
        row=self.rows[self.wrestler.current()].appearance;promotion=self.promotions[self.promotion.current()].id
        target=Source(self.e.assets,self.e.project_iso,dict(self.e.app.archive_edits),dict(self.e.app.replaced_files))
        def ready(proposal):
            if self.closed:return
            self.proposal=proposal
            for i,d in enumerate(proposal.dependencies):
                self.tree.insert('','end',iid=str(i),values=(d.category,'' if d.source is None else f'{d.source:04X}',d.name,d.action,'' if d.destination is None else f'{d.destination:04X}'),tags=(d.action,))
            self.sort.apply();self.export.state(['!disabled']);self.set_busy(False)
            blocked=sum(d.action=='Blocked' for d in proposal.dependencies)
            skipped=sum(d.action in ('Skipped','Fallback') for d in proposal.dependencies)
            adapted=sum(d.action=='Adapt' for d in proposal.dependencies)
            self.status.set(f'{blocked} unresolved dependencies. Nothing has been changed.' if blocked else f'Ready to import. {skipped} skipped settings or starter fallbacks; review the orange rows.' if skipped else f'Ready to import with {adapted} listed adaptations. Existing roster and created-wrestler slots are preserved.')
        partial=self.allow_partial.get();starter=self.starters[self.starter.current()].appearance if self.starter.current()>=0 else None
        template=(starter.file,starter.roster) if starter else None
        bank=self.gameplay.current() if self.source.assets.profile!='SLPM_656.02' else None
        source=self.source;cancelled=self.cancelled;progress=self.messages.put
        self.jobs.submit(lambda:prepare(source,target,row.file,row.roster,promotion=promotion,cancelled=cancelled,progress=progress,allow_partial=partial,template=template,source_bank=bank),ready,self.failure)

    def selected(self,event=None):
        ids=self.tree.selection()
        self.detail.set(self.proposal.dependencies[int(ids[0])].detail if ids and self.proposal else '')

    def destination_valid(self):
        e=self.e
        valid=not e.closed and not e.busy and e.assets is self.target_assets and self.token==e._project_token() and e.project_iso==e.app.current_iso_path
        # Parent windows remain usable. A form edit may not have reached the
        # project token yet; flush it before accepting the reviewed snapshot.
        if valid:
            if not e.flush_to_memory():
                self.status.set('Finish the pending editor change before importing.');return False
            valid=e.assets is self.target_assets and self.token==e._project_token()
        if not valid:self.status.set('The destination changed. Close and reopen Import Wrestler.')
        return valid

    def install(self):
        p=self.proposal;e=self.e
        if self.busy or not p or not p.ready or not self.destination_valid():return
        from koctool.projects.file_replacement import FileReplacement
        for path,edit,plan in p.updates:e.memory_session.begin(path)
        if p.executable!=e.assets.executable:e.memory_session.begin(e.assets.executable_key)
        for path,edit,plan in p.updates:
            e.app.archive_edits[path]=edit;e.app.replaced_files[path]=plan;e.memory_session.changed(path)
        if p.executable!=e.assets.executable:
            e.app.replaced_files[e.assets.executable_key]=FileReplacement(p.executable);e.memory_session.changed(e.assets.executable_key)
        e.assets=p.assets;e.snapshot=e._project_token()
        if self.panel:
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            self.panel.layout.catalogue=EditTextCatalogue(e.assets)
            self.panel.bank.current(0);self.panel.query.set('');self.panel.filter.set('All');self.panel.preview_key=None
            self.panel.refresh(p.target[1]);self.panel.layout.queue_buttons()
        else:
            e.records=WrestlerRecords(e.assets);e.changes.rebase();e._skill_modes={};e.current_key=None
            row=next(r for r in e.records.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==p.target)
            e.select_record(row.key,commit=False)
        e.status.set(f'Imported {p.name} as {p.target[1]:04X}. Save Changes keeps it in the project.')
        self.close()

    def export_review(self):
        if not self.proposal:return
        path=filedialog.asksaveasfilename(parent=self.window,title='Save wrestler import review',defaultextension='.json',filetypes=[('JSON review','*.json')])
        if path:
            p=self.proposal;Path(path).write_text(json.dumps({'wrestler':p.name,'ready':p.ready,'dependencies':[asdict(d) for d in p.dependencies]},ensure_ascii=False,indent=2),encoding='utf-8')

    def dispose(self):
        if self.closed:return
        self._finish_loading_progress()
        self.closed=True;self.cancelled.set();self.window.after_cancel(self.poll);self.jobs.close()
        self.preview.dispose()
        self.proposal=None;self.source=None;self.window._wrestler_import=None

    def close(self):
        self.dispose();self.window.destroy()


def open_wrestler_import(editor,*,panel=None):
    try:return WrestlerImportDialog(editor,panel=panel)
    except (ValueError,OSError) as exc:editor._failed(exc)
