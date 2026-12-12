"""Append normal-roster wrestlers or one of their four native attire slots."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk
from koctool.model.wrestler_additions import prepare,split
from koctool.model.wrestler_records import WrestlerRecords


class AddWrestlerDialog:
    def __init__(self,editor,file,identity,costume=1,*,operation='copy',panel=None):
        self.e=editor;self.panel=panel;self.operation=operation;self.file=file;self.identity=identity;self.costume=costume
        self.closed=False;self.working=False
        if editor.busy:return
        if not (panel.layout.flush() if panel else editor.flush_to_memory()):return
        modern=editor.assets.profile=='SLPM_656.02'
        records=WrestlerRecords(editor.assets)
        record=next(r for r in records.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==(file,identity,costume))
        if modern:
            ds,rs=split(editor.assets.text.read(file));descriptor=ds[identity];attire_count=descriptor[10]
        else:descriptor=None;attire_count=4
        if operation=='attire' and (not modern or file!=2000 or attire_count>=4):
            editor._failed(ValueError('Select a normal-roster wrestler with fewer than four attires.'));return
        w=self.window=tk.Toplevel(editor.window);w.withdraw();w.transient(editor.window)
        w.title({'copy':'Copy to Normal Roster','create':'Create New Wrestler','attire':'Add Attire'}[operation]);w.resizable(True,False)
        w._wrestler_add=self
        window_header(w,w.title())
        body=ttk.Frame(w,padding=12);body.pack(fill='both',expand=True)
        record=next(r for r in WrestlerRecords(editor.assets).rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==(file,identity,costume))
        ttk.Label(body,text=f'{identity:04X} - {record.appearance.name}',style='Subheading.TLabel',wraplength=520).pack(fill='x',pady=(0,12))
        self.promotions=[]
        if operation=='create':
            self.starters=[r for r in WrestlerRecords(editor.assets).visible_rows if r.appearance.costume==1]
            ttk.Label(body,text='Starter wrestler / template').pack(anchor='w')
            self.starter=ttk.Combobox(body,state='readonly',width=58,values=[f'{r.appearance.roster:04X} - {r.appearance.name} ({r.section})' for r in self.starters]);self.starter.pack(fill='x',pady=(4,12))
            self.starter.current(next((i for i,r in enumerate(self.starters) if (r.appearance.file,r.appearance.roster)==(file,identity)),0))
            self.first=tk.StringVar(w,'');self.last=tk.StringVar(w,'')
            for label,var in (('First name',self.first),('Second name',self.last)):
                ttk.Label(body,text=label).pack(anchor='w')
                ttk.Entry(body,textvariable=var).pack(fill='x',pady=(4,8))
        if operation in ('copy','create'):
            from koctool.model.stable_records import StableRecords,StableBank
            self.roster_bank=StableRecords(editor.assets.text).banks[0]
            self.promotions=[s for s in StableRecords(editor.assets.text).stables(self.roster_bank) if s.name and not s.reserved and s.availability in (0,1)]
            ttk.Label(body,text='Normal-roster promotion').pack(anchor='w')
            self.promotion=ttk.Combobox(body,state='readonly',width=58,values=[f'{s.id:04X} - {s.name}' for s in self.promotions]);self.promotion.pack(fill='x',pady=(4,12))
            if self.promotions:self.promotion.current(next((i for i,s in enumerate(self.promotions) if s.id==record.stable),0))
            count=len(StableRecords(editor.assets.text).members(self.roster_bank))
            note=f'Creates wrestler {count:04X} with all {attire_count} existing attire(s), appearance, moves and COM logic. The source stays available. All created-wrestler slots are preserved. New normal-roster entries are separate from the scenario rosters.'
        else:
            note=f'Creates attire {attire_count+1} of 4 by copying appearance {costume}. Edit the new attire in Wrestler Editor. Existing attires and created-wrestler slots are preserved.'
        if operation=='create':note='Creates a separate normal-roster wrestler using the starter’s appearance, moves and COM logic. All created-wrestler slots are preserved. Customize the new wrestler in Wrestler Editor.'
        ttk.Label(body,text=note,wraplength=520,justify='left').pack(fill='x',pady=(0,12))
        self.error=ttk.Label(body,foreground=ERROR_FOREGROUND,wraplength=520);self.error.pack(fill='x')
        action={'copy':'Copy to Roster','create':'Create Wrestler','attire':'Add Attire'}[operation]
        _,buttons=dialog_actions(w,primary=(action,self.add),cancel=('Cancel',self.close))
        self.add_button=buttons[action]
        w.bind('<Escape>',lambda event:self.close())
        w.protocol('WM_DELETE_WINDOW',self.close)
        from koctool.ui.windows import show_centered
        show_centered(w);w.grab_set()

    def add(self):
        if self.working:return
        e=self.e
        if e.snapshot!=e._project_token():self.error.configure(text='The project changed. Reopen this editor.');return
        promotion=self.promotions[self.promotion.current()].id if self.operation in ('copy','create') and self.promotions else None
        extra={}
        if self.operation=='create':
            starter=self.starters[self.starter.current()].appearance
            self.file,self.identity,self.costume=starter.file,starter.roster,starter.costume
            extra={'first':self.first.get(),'last':self.last.get()}
            if not any(v.strip() for v in extra.values()):self.error.configure(text='Enter a name for the new wrestler.');return
        self.working=True;e.busy=True;e._pending_change=True;self.add_button.state(['disabled'])
        token=e._project_token();e._start_import_progress('Creating and checking wrestler records...')
        def work():return prepare(e.assets,self.file,self.identity,self.costume,operation=self.operation,promotion=promotion,**extra)
        def finish():
            self.working=False;e.busy=False;e._pending_change=False;e._finish_import_progress()
            if not self.closed:self.add_button.state(['!disabled'])
        def failed(exc):
            finish()
            if not self.closed:self.error.configure(text=str(exc))
        def ready(value):
            finish()
            if self.closed:return
            if token!=e._project_token() or e.project_iso!=e.app.current_iso_path:
                self.error.configure(text='The project changed. Reopen this editor.');return
            changes,plan,exe,target=value;a=e.assets;text=a.text
            from koctool.projects.project_replacements import ArchiveEdit
            from koctool.projects.file_replacement import FileReplacement
            e.memory_session.begin(text.iso_key)
            if exe!=a.executable:
                e.memory_session.begin(a.executable_key);e.app.replaced_files[a.executable_key]=FileReplacement(exe)
                a.executable=exe;a.palette_engine.exe=exe;e.memory_session.changed(a.executable_key)
            e.app.archive_edits[text.iso_key]=ArchiveEdit(text.document,changes,text.game,None,text.baseline)
            e.app.replaced_files[text.iso_key]=plan;text.install(changes);e.memory_session.changed(text.iso_key)
            e.snapshot=e._project_token()
            if self.panel:
                self.panel.bank.current(0);self.panel.query.set('');self.panel.filter.set('All')
                self.panel.preview_key=None;self.panel.refresh(target[1]);self.panel.layout.queue_buttons()
            else:
                e.records=WrestlerRecords(a)
                e.changes.rebase()
                e._skill_modes={};e.current_key=None
                row=next(r for r in e.records.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==target)
                e.select_record(row.key,commit=False)
            self.close();e.status.set(f'Wrestler {target[1]:04X}, attire {target[2]} is ready. Save Changes keeps it in the project.')
        e.jobs.submit(work,ready,failed)

    def close(self):
        self.closed=True;self.first=None;self.last=None;self.window._wrestler_add=None;self.window.destroy()
