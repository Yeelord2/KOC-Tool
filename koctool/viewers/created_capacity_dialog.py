"""Created-slot capacity and extracted native save migration."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk,filedialog
from pathlib import Path
from koctool.model import created_wrestler_capacity as capacity


class CreatedCapacityDialog:
    def __init__(self,panel):
        self.panel=panel;self.e=e=panel.e;self.closed=False;self.working=False
        if e.busy or e._pending_change:return
        self.current=capacity.capacity(e.assets.executable)
        self.save_name='EditData' if e.assets.profile==capacity.PROFILE else 'EditWrestler'
        w=self.window=tk.Toplevel(e.window);w.withdraw();w.title('Created-wrestler Capacity');w.transient(e.window)
        w.resizable(True,False);window_header(w,'Created-wrestler capacity')
        body=ttk.Frame(w,padding=12);body.pack(fill='both',expand=True)
        self.capacity_text=tk.StringVar(w,f'Current capacity: {self.current} slots')
        ttk.Label(body,textvariable=self.capacity_text,wraplength=560).pack(anchor='w')
        row=ttk.Frame(body);row.pack(fill='x',pady=12)
        ttk.Label(row,text='New capacity').pack(side='left',padx=(0,12))
        self.value=tk.StringVar(w,str(max(self.current,128)))
        self.spin=ttk.Spinbox(row,from_=self.current,to=capacity.MAXIMUM,textvariable=self.value,width=8);self.spin.pack(side='left')
        ttk.Label(body,text='Existing normal-roster wrestlers and created wrestlers keep their IDs and data. '
            'Slots can be increased up to 500. Reducing the capacity is not supported.',wraplength=560,justify='left').pack(fill='x',pady=(0,12))
        ttk.Label(body,text=f'Convert an existing {self.save_name}.sav for use with the increased capacity. '
            'The converter works with an extracted save file and writes a separate copy; it does not edit a memory-card image.',
            wraplength=560,justify='left').pack(fill='x')
        self.error=ttk.Label(body,text='',wraplength=560,foreground=ERROR_FOREGROUND);self.error.pack(fill='x',pady=(12,0))
        _,buttons=dialog_actions(w,primary=('Increase Slots',self.increase),cancel=('Close',self.close),
            secondary=((f'Convert {self.save_name}.sav...',self.convert_save),))
        self.convert=buttons[f'Convert {self.save_name}.sav...']
        self.convert.state(['!disabled' if self.current>100 else 'disabled'])
        self.apply=buttons['Increase Slots']
        self.apply.state(['disabled' if self.current>=capacity.MAXIMUM else '!disabled'])
        w.bind('<Escape>',lambda event:self.close())
        w.protocol('WM_DELETE_WINDOW',self.close)
        from koctool.ui.windows import show_centered
        show_centered(w);w.grab_set()

    def increase(self):
        if self.working:return
        e=self.e
        if not self.panel.layout.flush():return
        try:
            n=int(self.value.get())
            if not self.current<n<=capacity.MAXIMUM:raise ValueError(f'Choose {self.current+1} to {capacity.MAXIMUM} slots.')
            if e.snapshot!=e._project_token():raise ValueError('The project changed. Reopen this editor.')
        except ValueError as exc:self.error.configure(text=str(exc));return
        token=e._project_token();self.working=True;e.busy=True;e._pending_change=True
        self.apply.state(['disabled']);self.convert.state(['disabled']);self.spin.state(['disabled'])
        e._start_import_progress('Expanding and checking created-wrestler slots...')
        def finish():
            self.working=False;e.busy=False;e._pending_change=False;e._finish_import_progress()
            if not self.closed:
                self.apply.state(['disabled' if self.current>=capacity.MAXIMUM else '!disabled']);self.spin.state(['!disabled'])
                self.convert.state(['!disabled' if self.current>100 else 'disabled'])
        def failed(exc):
            finish()
            if not self.closed:self.error.configure(text=str(exc))
        def ready(result):
            finish()
            if self.closed:return
            if token!=e._project_token() or e.project_iso!=e.app.current_iso_path:
                self.error.configure(text='The project changed. Reopen this editor.');return
            changes,plan,exe=result;a=e.assets;text=a.text
            from koctool.projects.project_replacements import ArchiveEdit
            from koctool.projects.file_replacement import FileReplacement
            e.memory_session.begin(a.executable_key)
            if changes is not None:e.memory_session.begin(text.iso_key)
            e.app.replaced_files[a.executable_key]=FileReplacement(exe);a.executable=exe;a.palette_engine.exe=exe
            e.memory_session.changed(a.executable_key)
            if changes is not None:
                e.app.archive_edits[text.iso_key]=ArchiveEdit(text.document,changes,text.game,None,text.baseline)
                e.app.replaced_files[text.iso_key]=plan;text.install(changes);e.memory_session.changed(text.iso_key)
            e.snapshot=e._project_token();self.panel.preview_key=None;self.panel.refresh();self.panel.layout.queue_buttons()
            self.current=n;self.capacity_text.set(f'Current capacity: {n} slots');self.convert.state(['!disabled'])
            self.apply.state(['disabled' if n>=capacity.MAXIMUM else '!disabled'])
            self.error.configure(text=f'{n} slots are staged. Save Changes keeps the expansion. You can now convert an existing save.')
            self.value.set(str(n));self.spin.configure(from_=n)
            e.status.set(f'Created-wrestler capacity: {n}. Save Changes, Save Project and Build ISO to apply.')
        e.jobs.submit(lambda:capacity.prepare(e.assets,n),ready,failed)

    def convert_save(self):
        if self.working or self.e.busy:return
        name=filedialog.askopenfilename(parent=self.window,title=f'Select extracted {self.save_name}.sav',filetypes=(('KOC save','*.sav'),('All files','*.*')))
        if not name:return
        try:
            original=Path(name).read_bytes();converted,previous=capacity.migrate_save(original,self.e.assets)
            if previous==self.current:
                self.error.configure(text='This save already matches the current capacity. No file was written.');return
            output=filedialog.asksaveasfilename(parent=self.window,title='Save converted copy',initialdir=str(Path(name).parent),
                initialfile=f'{self.save_name}-{self.current}-slots.sav',defaultextension='.sav',filetypes=(('KOC save','*.sav'),))
            if not output:return
            if Path(output).resolve()==Path(name).resolve():raise ValueError('Choose a separate output file so the original save is preserved.')
            Path(output).write_bytes(converted)
            self.error.configure(text=f'Converted {previous} to {self.current} slots: {Path(output).name}. Use the copy with the rebuilt game.')
        except (OSError,ValueError) as exc:self.error.configure(text=str(exc))

    def close(self):
        if self.working:return
        self.closed=True;self.window.destroy()
