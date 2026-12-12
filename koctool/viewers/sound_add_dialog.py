"""Add independent entrance audio or a shared Voice 1 / Voice 2 choice."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk

class AddSoundDialog:
    def __init__(self,layout,key,code,name,*,panel=None):
        self.layout=layout;self.e=layout.e;self.key=key;self.code=code;self.panel=panel;self.closed=False;self.working=False
        if not layout.flush():return
        w=self.window=tk.Toplevel(self.e.window);w.withdraw();w.transient(self.e.window);w.title('Add Voice' if key.startswith('profile.') else 'Add Sound');w.geometry('620x245');w._add_sound=self
        w.resizable(True,False)
        window_header(w,w.title())
        form=ttk.Frame(w,padding=12);form.pack(fill='both',expand=True);form.columnconfigure(1,weight=1)
        ttk.Label(form,text=f'Based on {code:04X} · {name}',wraplength=585).grid(row=0,column=0,columnspan=2,sticky='w',pady=(0,12))
        ttk.Label(form,text='New name').grid(row=1,column=0,padx=(0,10));self.name=tk.StringVar(w,'New '+name)
        ttk.Entry(form,textvariable=self.name).grid(row=1,column=1,sticky='ew')
        note='Adds a separate voice bank and a new choice shared by Voice 1 and Voice 2.' if key.startswith('profile.') else 'Adds a separate audio file and a new catalogue entry.'
        ttk.Label(form,text=note+' Then use Import to replace the new sound with an audio file or a sound from another KOC disc.',wraplength=585,justify='left').grid(row=2,column=0,columnspan=2,sticky='w',pady=12)
        self.error=ttk.Label(form,foreground=ERROR_FOREGROUND,wraplength=585);self.error.grid(row=3,column=0,columnspan=2,sticky='ew')
        action='Add Voice' if key.startswith('profile.') else 'Add Sound'
        _,buttons=dialog_actions(w,primary=(action,self.add),cancel=('Cancel',self.close))
        self.button=buttons[action]
        w.bind('<Escape>',lambda event:self.close())
        w.protocol('WM_DELETE_WINDOW',self.close)
        from koctool.ui.windows import show_centered
        show_centered(w);w.grab_set()

    def add(self):
        if self.working:return
        from koctool.model.sound_additions import prepare_add
        e=self.e;c=self.layout.catalogue;token=e._project_token();name=self.name.get()
        if self.code==65535:self.error.configure(text='Select a real sound as the starting point.');return
        self.working=True;e.busy=True;e._pending_change=True;self.button.state(['disabled']);self.layout.stop_audio()
        e._start_import_progress('Adding and validating sound files…')
        edits=dict(e.app.archive_edits);files=dict(e.app.replaced_files)
        def finish():
            self.working=False;e.busy=False;e._pending_change=False;e._finish_import_progress()
            if not self.closed:self.button.state(['!disabled'])
        def failed(exc):
            finish()
            if not self.closed:self.error.configure(text=str(exc))
        def ready(result):
            finish()
            if self.closed:return
            if token!=e._project_token():self.error.configure(text='Project content changed. Reopen this window.');return
            proposals,exe,code,index=result
            from koctool.projects.file_replacement import FileReplacement
            for path,edit,plan in proposals:e.memory_session.begin(path)
            if exe!=e.assets.executable:
                e.memory_session.begin(e.assets.executable_key);e.app.replaced_files[e.assets.executable_key]=FileReplacement(exe)
                e.assets.executable=exe;e.assets.palette_engine.exe=exe;e.memory_session.changed(e.assets.executable_key)
            for path,edit,plan in proposals:
                e.app.archive_edits[path]=edit;e.app.replaced_files[path]=plan;e.memory_session.changed(path)
                if path==e.assets.text.iso_key:e.assets.text.install(edit.replacements)
            e.snapshot=e._project_token();self.layout.refresh()
            if self.panel:
                self.panel.query.set('');self.panel.availability.filter.set('All');self.panel.refresh(index);self.panel.selected()
            else:
                for p in self.layout.panels:
                    if p.rows.group and p.rows.group.sound in ('profile.voice1','profile.voice2'):
                        p.rows.query.set('');p.rows.render()
                        if p.rows.table.exists(str(index)):p.rows.table.selection_set(str(index));p.rows.table.focus(str(index));p.rows.table.see(str(index))
            e.status.set(f'Added sound {code:04X}. Import audio into the new entry, then Save Changes and save the project.')
            self.close();self.layout.queue_buttons()
        e.jobs.submit(lambda:prepare_add(c,self.key,self.code,name,e.project_iso,edits,files),ready,failed)

    def close(self):
        if self.closed:return
        self.closed=True;self.name=None;self.window._add_sound=None;self.window.destroy()
