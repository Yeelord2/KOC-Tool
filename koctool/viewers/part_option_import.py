"""Per-option file and ISO import actions for Edit Mode catalogues."""
from koctool.ui.window_layout import window_header, dialog_actions
from threading import Event
import tkinter as tk
from tkinter import ttk,filedialog
from koctool.model.wrestler_audio import catalogue_sound_id


def show_import(layout,group,row,button):
    if layout.e.busy:return
    asset=group.part is not None and row.code is not None and not row.detail
    sound=group.sound and row.code not in (None,65535) and not row.detail
    if asset:
        from_file=lambda:layout.import_part(group.part,row.code,False)
        from_iso=lambda:layout.import_part(group.part,row.code,True)
    elif sound:
        from_file=lambda:import_sound_file(layout,group,row)
        from_iso=lambda:SoundSource(layout,group,row)
    else:return
    from koctool.ui.import_menu import show_asset_import
    return show_asset_import(layout.e.window,button,from_file,from_iso)


def import_part_file(e):
    from koctool.viewers.part_variation_dialog import PartVariationDialog
    return PartVariationDialog(e)


def import_sound_file(layout,group,row):
    path=filedialog.askopenfilename(parent=layout.e.window,title='Import sound',filetypes=[('Audio','*.wav *.mp3 *.flac *.ogg *.adx *.vag *.adpcm'),('All files','*.*')])
    if not path:return
    from koctool.conversion.audio_conversion import decode_audio
    def read():
        pcm,info=decode_audio(path,raw_rate=48000)
        return pcm,info.sample_rate
    import_sound(layout,group.sound,row.code,read,path)


def import_sound(layout,key,code,read,label,*,name_ref=None,name=None):
    e=layout.e
    if e.busy or not layout.flush():return
    layout.stop_audio();e.busy=True;e._pending_change=True
    e._start_import_progress('Converting and validating imported sound…')
    token=e.snapshot;edits=dict(e.app.archive_edits);files=dict(e.app.replaced_files)
    def work():
        from koctool.model.part_sound_import import prepare_sound_import
        pcm,rate=read()
        return prepare_sound_import(e.assets,key,code,e.project_iso,edits,files,pcm,rate,label,name_ref=name_ref,name=name)
    def ready(proposal):
        e._finish_import_progress()
        e.busy=False;e._pending_change=False
        if e._project_token()!=token or e.app.current_iso_path!=e.project_iso:
            e._failed(ValueError('The project changed while importing the sound. Please retry.'));return
        proposals,executable,imported_name=proposal
        if imported_name is not None:layout.remember_default(name_ref)
        from koctool.model.part_sound_import import sound_target
        archive,indices,_=sound_target(layout.catalogue.details,key,code)
        sound_path='/DATA/'+archive
        for path,edit,plan in proposals:
            if plan is None:continue
            e.memory_session.begin(path)
            previous=e.app.archive_edits.get(path)
            if path==sound_path:
                before=previous.replacements if previous else {}
                tracked={i:edit.replacements[i] for i in indices}
                layout.record_assets(('sound',key,code),path,{i:before[i] for i in indices if i in before},tracked)
                edit.replacements.update(tracked)
            e.app.archive_edits[path]=edit;e.app.replaced_files[path]=plan;e.memory_session.changed(path)
            if path==e.assets.text.iso_key:e.assets.text.install(edit.replacements)
        if executable is not None:
            from koctool.projects.file_replacement import FileReplacement
            path=e.assets.executable_key;e.memory_session.begin(path)
            e.app.replaced_files[path]=FileReplacement(executable);e.assets.executable=executable
            e.assets.palette_engine.exe=executable;e.memory_session.changed(path)
        e.snapshot=e._project_token()
        layout.refresh()
        # Preserve the selected row and repaint values/feedback immediately,
        # including the separate voice tables under Profile and Skills.
        layout.update_row_styles()
        e.status.set('Sound imported'+(' with its name' if imported_name is not None else '')+'. Save Changes keeps it in the project session.')
        explorer=getattr(e.app,'iso_tool_window',None)
        if explorer and explorer.window.winfo_exists():explorer.refresh_highlighting();explorer._update_replacement_status()
    e.jobs.submit(work,ready,e._failed)


from koctool.ui.loading import EditorLoading


class SoundSource(EditorLoading):
    """Native, ordered sound selectors for copying between all three discs."""
    def __init__(self,layout,group,row):
        from koctool.iso.inventory_reader import GAMES
        from koctool.ui.default_isos import load_default_isos, initial_import_source
        from koctool.paths import APP_DIR
        from koctool.ui.jobs import BackgroundJobs
        self.layout=layout;self.group=group;self.row=row;self.assets=None;self.closed=False;self.generation=0
        self.transport=None;self.cancelled=Event();self.timer=None
        self.window=tk.Toplevel(layout.e.window);self.window.withdraw();self.window.transient(layout.e.window);self.window.title('King of Colosseum Tool: Import Sound');self.window.geometry('820x270');self.window.resizable(True,False)
        self.jobs=BackgroundJobs(self.window);self.window.protocol('WM_DELETE_WINDOW',self.close)
        self.window.bind('<Destroy>',self.close,add='+')
        self.paths=load_default_isos(getattr(layout.e.app,'config_file',str(APP_DIR/'KOCTool.ini')))
        self.paths[layout.e.assets.profile]=self.paths.get(layout.e.assets.profile) or layout.e.project_iso
        self.serials=tuple(GAMES)
        window_header(self.window,'Import Sound')
        form=ttk.Frame(self.window,padding=12);form.pack(fill='both',expand=True);form.columnconfigure(1,weight=1)
        ttk.Label(form,text='Source Game').grid(row=0,column=0,sticky='w',padx=(0,10))
        self.game=ttk.Combobox(form,state='readonly',values=[GAMES[s][1] for s in self.serials]);self.game.grid(row=0,column=1,sticky='ew')
        self.game.current(self.serials.index(initial_import_source(layout.e.assets.profile,self.paths)));self.game.bind('<<ComboboxSelected>>',lambda event:self.load())
        ttk.Button(form,text='Browse ISO…',command=lambda:self.load(True)).grid(row=0,column=2,padx=(6,0))
        ttk.Label(form,text='Category').grid(row=1,column=0,sticky='w',pady=10)
        self.kind=ttk.Combobox(form,state='readonly');self.kind.grid(row=1,column=1,sticky='ew');self.kind.bind('<<ComboboxSelected>>',lambda event:self.populate())
        ttk.Label(form,text='Sound').grid(row=2,column=0,sticky='w')
        self.sound=ttk.Combobox(form,state='readonly');self.sound.grid(row=2,column=1,sticky='ew');self.sound.bind('<<ComboboxSelected>>',self.selected)
        self.sound_menu=tk.Menu(self.sound,tearoff=False)
        self.sound_menu.add_command(label='Copy',command=self.copy_name)
        self.sound.bind('<Button-3>',lambda event:self.sound_menu.tk_popup(event.x_root,event.y_root))
        self.sound.bind('<Control-c>',lambda event:self.copy_name() or 'break')
        self.play_button=ttk.Button(form,text='Play',command=self.play);self.play_button.grid(row=2,column=2,padx=(6,0))
        from koctool.ui.status_bar import StatusBar
        self.status=tk.StringVar(self.window,'')
        self.status_bar=StatusBar(self.window,textvariable=self.status);self.status_bar.pack(side='bottom',fill='x',before=form)
        self.import_name=tk.BooleanVar(self.window,True)
        self.name_check=ttk.Checkbutton(form,text='Import Name',variable=self.import_name)
        self.name_check.grid(row=3,column=1,sticky='w',pady=(12,0))
        if row.ref is None:self.import_name.set(False);self.name_check.state(['disabled'])
        _,buttons=dialog_actions(self.window,primary=('Import Sound',self.copy),cancel=('Cancel',self.close))
        self.import_button=buttons['Import Sound']
        self.window.bind('<Escape>',lambda event:self.close())
        from koctool.ui.windows import show_centered,raise_owned
        show_centered(self.window);raise_owned(self.window,layout.e.window)
        self.load()

    def load(self,browse=False):
        from koctool.ui.default_isos import validate_iso
        from koctool.model.edit_mode_assets import EditModeAssets
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        serial=self.serials[self.game.current()];path=self.paths.get(serial)
        if browse or not path:path=filedialog.askopenfilename(parent=self.window,title='Source game ISO',filetypes=[('ISO','*.iso')])
        if not path:return
        self.stop();self.generation+=1;generation=self.generation;self.assets=None
        self.play_button.state(['disabled']);self.import_button.state(['disabled'])
        loading=self._start_loading_progress(self.game.get(),title='Loading Sounds')
        def work():
            source=EditModeAssets.open(validate_iso(path,serial),include_presets=False,progress=loading.report)
            return source,EditTextCatalogue(source)
        def ready(value):
            if self.closed or generation!=self.generation:return
            self.assets,c=value;self.details=c.details;self.path=path;self.paths[serial]=path
            self.groups=[('Voices','profile.voice1',[(code,c.read(ref)) for code,ref in c.profile_options['voice1']])]
            for n,title in enumerate(('Introductory Speech','Theme Music','Entrance Call','Ring Announcement'),21 if c.modern else 19):
                self.groups.append((title,f'entrance.{n}',[(catalogue_sound_id(self.assets.profile,r['source']),r['name']) for r in self.assets.category(n)]))
            self.kind.configure(values=[g[0] for g in self.groups])
            role=0 if self.group.sound.startswith('profile') else int(self.group.sound.split('.')[1])-(20 if self.layout.catalogue.modern else 18)
            self.kind.current(role);self.populate();self.status.set('Choose a sound, then Play or Import.')
            self._finish_loading_progress()
        def failed(exc):
            if self.closed or generation!=self.generation:return
            self._finish_loading_progress();self.status.set(str(exc))
        self.jobs.submit(work,ready,failed)

    def populate(self):
        self.stop()
        _,self.key,self.options=self.groups[self.kind.current()]
        self.sound.configure(values=[name for _,name in self.options]);self.sound.current(0)
        self.selected()

    def selected(self,event=None):
        self.stop()
        available=self.assets is not None and self.sound.current()>=0 and self.options[self.sound.current()][0]!=65535
        for button in (self.play_button,self.import_button):button.state(['!disabled'] if available else ['disabled'])

    def copy_name(self):
        value=self.sound.get()
        self.window.clipboard_clear();self.window.clipboard_append(value)
        return 'break'

    def read(self):
        from koctool.model.wrestler_audio import prepare_audio
        if self.assets is None or self.sound.current()<0:raise ValueError('Select a source sound.')
        code=self.options[self.sound.current()][0]
        if code==65535:raise ValueError('None has no sound to import.')
        details,key,path=self.details,self.key,self.path
        return lambda:prepare_audio(details,key,code,path,{},{},Event())

    def play(self):
        if self.transport or self.play_button.cget('text')=='Stop':self.stop();return
        try:read=self.read()
        except ValueError as exc:self.status.set(str(exc));return
        self.cancelled=token=Event();self.play_button.configure(text='Stop')
        def ready(result):
            if self.closed or token.is_set():return
            from koctool.viewers.ArchivePreview import PCMTransport
            try:self.transport=PCMTransport(*result);self.transport.play_pause();self.tick()
            except Exception as exc:failed(exc)
        def failed(exc):
            if not self.closed and not token.is_set():self.stop();self.status.set(str(exc))
        self.jobs.submit(read,ready,failed)

    def tick(self):
        self.timer=None
        if not self.transport or not self.transport.playing:self.stop();return
        self.timer=self.window.after(100,self.tick)

    def stop(self):
        self.cancelled.set()
        if self.timer:self.window.after_cancel(self.timer);self.timer=None
        if self.transport:self.transport.stop();self.transport=None
        if self.play_button.winfo_exists():self.play_button.configure(text='Play')

    def copy(self):
        try:read=self.read()
        except ValueError as exc:self.status.set(str(exc));return
        name=self.options[self.sound.current()][1] if self.import_name.get() else None
        self.stop();import_sound(self.layout,self.group.sound,self.row.code,read,self.path,name_ref=self.row.ref,name=name);self.close()

    def close(self,event=None):
        if self.closed or event is not None and event.widget is not self.window:return
        self._finish_loading_progress()
        self.closed=True;self.stop();self.jobs.close()
        if self.window.winfo_exists():self.window.destroy()
        self.status=None
