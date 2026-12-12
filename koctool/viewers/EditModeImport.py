"""The same Edit Mode browser, backed by a read-only source disc."""
import copy
from queue import SimpleQueue, Empty
from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from koctool.viewers.EditModeViewer import EditModeViewer
from koctool.iso.inventory_reader import GAMES
from koctool.ui.default_isos import load_default_isos, validate_iso, show_default_isos, initial_import_source
from koctool.model.edit_transfer import prepare_import, component, entries
from koctool.projects.project_replacements import ArchiveEdit


class EditModeImport(EditModeViewer):
    start_maximized = False

    def __init__(self,target,*,destination_file=None):
        self.destination_file=destination_file
        self.target=target;self.target_result=target.result;self.target_token=target._project_token()
        self.target_assets=target.assets
        self.target_selection=copy.deepcopy(target.selection)
        self.target_key=getattr(target,'current_key',None)
        self.closed=True
        from koctool.paths import APP_DIR
        self.config_file=getattr(target.app,'config_file',str(APP_DIR/'KOCTool.ini'))
        self.paths=load_default_isos(self.config_file)
        self.paths.setdefault(target.assets.profile,'')
        if not self.paths[target.assets.profile]:self.paths[target.assets.profile]=target.project_iso
        serial=initial_import_source(target.assets.profile,self.paths)
        try:path=validate_iso(self.paths[serial],serial)
        except (OSError,ValueError) as exc:
            messagebox.showerror('Import source ISO',str(exc),parent=target.window);return
        self.source_serial=serial
        app=SimpleNamespace(current_iso_path=path,archive_edits={},replaced_files={},iso_tool_window=None)
        super().__init__(target.window,app)
        self.window.title('King of Colosseum Tool: Import Edit Mode Parts')
        from koctool.ui.windows import raise_owned
        raise_owned(self.window,target.window)

    def _build(self):
        self.window.transient(self.target.window)
        from koctool.viewers.part_import_layout import PartImportLayout
        PartImportLayout(self)
        self.import_layout.load_destination()

    def reload(self):
        if self.closed or self.busy:return
        from koctool.model.edit_mode_assets import EditModeAssets
        self.busy=True;self.import_layout.set_enabled(False)
        path=self.project_iso
        loading=self._start_loading_progress(GAMES[self.source_serial][1])
        def ready(assets):
            self.busy=False
            if path!=self.project_iso:
                self._finish_loading_progress();return
            self.assets=assets;self.snapshot=self._project_token()
            loading.report('Preparing part list…',97)
            self.import_layout.loaded()
            if not self.import_layout.source_rows:self._finish_loading_progress()
        self.jobs.submit(lambda:EditModeAssets.open(path,self.app.archive_edits,self.app.replaced_files,include_presets=False,
            progress=loading.report),ready,self._failed)

    def _change_project(self):
        if self.busy:return
        path=filedialog.askopenfilename(parent=self.window,title='Import from KOC project',filetypes=[('KOC projects','*.kocproj')])
        if not path:return
        try:
            import json
            project=Path(path);data=json.loads(project.read_text(encoding='utf-8'))
            iso=Path(data['source_iso'])
            if not iso.is_absolute():iso=project.parent/iso
            if not iso.is_file():
                choice=filedialog.askopenfilename(parent=self.window,title='Locate this project’s source ISO',filetypes=[('ISO images','*.iso')])
                if not choice:return
                iso=Path(choice)
        except (OSError,ValueError,KeyError) as exc:self._failed(exc);return
        self.cancelled.set();self.serial+=1;self.busy=True;self.import_layout.set_enabled(False)
        loading=self._start_loading_progress(project.stem)
        def work():
            from koctool.projects.project_replacements import load_project_assets
            from koctool.model.edit_mode_assets import EditModeAssets
            files,edits,_=load_project_assets(path,data,source_iso=str(iso),progress=loading.report)
            assets=EditModeAssets.open(str(iso),edits,files,include_presets=False,progress=loading.report)
            return assets,files,edits
        def ready(value):
            if self.closed:return
            self.assets,files,edits=value;self.busy=False
            self.source_serial=self.assets.profile;self.source_game.set(GAMES[self.source_serial][1])
            self.project_iso=self.app.current_iso_path=str(iso);self.app.archive_edits=edits;self.app.replaced_files=files
            self.snapshot=self._project_token();self.result=None;self.import_layout.loaded()
            if not self.import_layout.source_rows:self._finish_loading_progress()
            self.status.set('Source project: '+project.stem)
        self.jobs.submit(work,ready,self._failed)

    def _populate_tree(self,**kwargs):self.import_layout.populate()

    def select_part(self,cat,index,*,reveal=True):
        from koctool.model.part_preview import preview_selection
        if (self.busy or getattr(self,'destination_pending',False) or not self.target_result
                or cat!=self.import_layout.cat or index not in {i for i,_ in self.import_layout.source_rows}):return
        try:self.selection=preview_selection(self.assets,self.target_result['state'],cat,index)
        except (ValueError,IndexError,StopIteration):
            self.selection=copy.deepcopy(self.target_result['state']);self.selection.active=cat;self.selection.choices[cat]=index
        self.import_layout.building=True
        iid=f'part:{cat}:{index}'
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            if reveal:self.tree.see(iid)
        self.import_layout.building=False;self._request_frame()

    def _request_frame(self,**kwargs):
        from threading import Event
        self.cancelled.set();self.cancelled=Event();self.serial+=1
        token=self.serial;cancelled=self.cancelled;assets=self.assets;state=copy.deepcopy(self.selection)
        self.frame_pending=True;self.import_layout.set_enabled(False)
        self._start_frame_loading_progress()
        def ready(result):
            if token!=self.serial or result is None:return
            self.frame_pending=False;self.result=result;self.import_layout.show_source(result)
            self._finish_loading_progress()
            self.status.set('Ready')
        def failed(exc):
            if token==self.serial:self.frame_pending=False;self._failed(exc)
        from koctool.model.part_preview import import_preview
        self.jobs.submit(lambda:import_preview(assets,state,state.active,state.choices[state.active],cancelled,palette_overrides=self.import_layout.source_palette_values(state)),ready,failed)

    def _change_game(self,event=None,*,browse=False):
        if self.busy:
            self.source_game.set(GAMES[self.source_serial][1]);return
        serial=next(s for s,v in GAMES.items() if v[1]==self.source_game.get())
        path=self.paths.get(serial,'')
        if browse or not path:
            path=filedialog.askopenfilename(parent=self.window,title=GAMES[serial][1],filetypes=[('ISO images','*.iso')])
        if not path:self.source_game.set(GAMES[self.source_serial][1]);return
        try:path=validate_iso(path,serial)
        except (OSError,ValueError) as exc:
            self.source_game.set(GAMES[self.source_serial][1]);self._failed(exc);return
        self.paths[serial]=path;self.source_serial=serial
        self.app.archive_edits={};self.app.replaced_files={}
        self.cancelled.set();self.serial+=1
        self.project_iso=self.app.current_iso_path=path
        self.assets=self.result=None
        self.import_layout.source_rows=[];self.import_layout.populate();self.reload()

    def _settings(self):
        settings=show_default_isos(self.window,self.config_file)
        self.window.wait_window(settings)
        self.paths.update(load_default_isos(self.config_file))

    def _file_row(self,parent,number,*,picture=None,part=''):
        row=super()._file_row(parent,number,picture=picture,part=part)
        controls=self.file_controls[number] if picture is None else self.picture_controls[number,picture]
        controls['reset'].pack_forget()
        controls['replace'].configure(text='Import',command=lambda:self.import_file(number,picture))
        controls['replace'].configure(width=7)
        return row

    def _edit_name(self,event=None):return 'break'
    def rename_part(self,*args,**kwargs):return
    def replace_file(self,*args,**kwargs):return
    def open_import(self):return

    def _destination_ok(self):
        t=self.target
        # A fresh render of the same selection gets a new serial and result
        # object. Neither changes the import destination. Compare the actual
        # selection and project snapshot, including pending selection changes.
        if (t.closed or t.busy or t.assets is not self.target_assets
                or t.selection!=self.target_selection or not t.result
                or t.result['state']!=self.target_result['state']
                or getattr(t,'current_key',None)!=self.target_key or t._project_token()!=self.target_token
                or t.app.current_iso_path!=t.project_iso):
            raise ValueError('The destination changed. Close this browser and open Import again from the desired part.')

    def import_part(self):
        if self.destination_file:
            if not self.result:return
            dn,dp=self.destination_file
            if dp is None:
                role=next(role for role,e in entries(self.target_result).items() if e.index==dn)
                source=entries(self.result).get(role)
                if source is None:self._failed(ValueError('Choose a source with the same model component.'));return
                self.import_file(source.index,None)
            else:
                target=next(c for c in self.target_result['cards'] if (c['file_id'],c['picture'])==(dn,dp))
                source=next((c for c in self.result['cards'] if c.get('component')==target.get('component')
                    and c['slot']==target['slot'] and (target.get('component')!='Head' or c['picture']==dp)),None)
                if source is None:self._failed(ValueError('Choose a source containing this texture slot.'));return
                self.import_file(source['file_id'],source['picture'])
            return
        models,textures,name=self.import_models.get(),self.import_textures.get(),self.import_names.get()
        colours=self.import_colours.get()
        if not models and not textures and not colours:
            if name:self.import_name()
            return
        self._import(models=models,textures=textures,name=name,colours=colours)

    def import_file(self,number,picture):
        if not self.result or self.busy:return
        try:
            if self.destination_file:
                dn,dp=self.destination_file
                if (picture is None)!=(dp is None):raise ValueError('Choose the same file type as the destination.')
                if picture is None:
                    sr=next(role for role,e in entries(self.result).items() if e.index==number)
                    dr=next(role for role,e in entries(self.target_result).items() if e.index==dn)
                    if sr!=dr:raise ValueError('Choose the same model component as the destination.')
                else:
                    source=next(c for c in self.result['cards'] if (c['file_id'],c['picture'])==(number,picture))
                    target=next(c for c in self.target_result['cards'] if (c['file_id'],c['picture'])==(dn,dp))
                    if (source.get('component'),source['slot'])!=(target.get('component'),target['slot']):
                        raise ValueError('Choose the same texture component and slot as the destination.')
                    if target.get('component')=='Head' and picture!=dp:
                        raise ValueError('Choose the matching head texture picture.')
            elif picture is None:
                role=next(role for role,entry in entries(self.result).items() if entry.index==number)
                if role not in entries(self.target_result):raise ValueError('This model component is absent from the destination.')
                dn=entries(self.target_result)[role].index;dp=None
            else:
                card=next(c for c in self.result['cards'] if (c['file_id'],c['picture'])==(number,picture))
                role=card.get('component',component(self.result))
                match=next((c for c in self.target_result['cards'] if c.get('component',component(self.target_result))==role
                    and c['slot']==card['slot'] and (role!='Head' or c['picture']==picture)),None)
                if match is None:raise ValueError('This texture slot is absent from the destination.')
                dn,dp=match['file_id'],match['picture']
            self._import(one_file=(number,dn,picture,dp))
        except (ValueError,StopIteration) as exc:self._failed(exc)

    def _import(self,**options):
        if self.busy or not self.result or getattr(self,'frame_pending',False):return
        try:self._destination_ok()
        except ValueError as exc:self._failed(exc);return
        if options.get('colours') and self.import_layout.destination_colour_overrides:
            from koctool.model.part_colour_transfer import raw_colour
            options['default_values']={ref:raw_colour(self.target.assets,value) for ref,value in self.import_layout.destination_colour_overrides.items()}
        source,source_result=self.assets,self.result
        target,target_result=self.target.assets,self.target_result
        self.busy=True;self._pending_change=True
        self.import_layout.set_enabled(False)
        self._start_import_progress('Converting and validating imported parts…')
        self.cancelled.set();self.serial+=1
        progress=SimpleQueue()
        def poll_progress():
            self._progress_timer=None
            if self.closed or not self.busy:return
            try:
                while True:
                    message=progress.get_nowait()
                    if self.import_progress:self.import_progress.set_text(message)
            except Empty:pass
            self._progress_timer=self.window.after(100,poll_progress)
        poll_progress()
        def ready(proposal):
            self._finish_import_progress();self.busy=False;self._pending_change=False
            try:self._destination_ok()
            except ValueError as exc:self._failed(exc);return
            changes,plan,numbers=proposal;t=self.target
            state=target_result['state'];key=('part',state.active,state.choices.get(state.active))
            if (proposal.colours or proposal.names or proposal.head_flags) and hasattr(t,'part_layout'):
                layout=t.part_layout
                try:
                    for ref in (*proposal.colours,*proposal.names,*proposal.head_flags):layout.remember_default(ref)
                except (ValueError, KeyError, IndexError) as exc:
                    self._failed(exc);return
                if proposal.colours:layout.row_changes.colours.setdefault(key,{}).update(proposal.colours)
            if hasattr(t,'record_import'):t.record_import(key,proposal,target.replacements)
            if proposal.text_plan is not None:
                text=target.text;t.memory_session.begin(text.iso_key)
                t.app.archive_edits[text.iso_key]=ArchiveEdit(text.document,proposal.text_changes,text.game,None,text.baseline)
                t.app.replaced_files[text.iso_key]=proposal.text_plan
                text.install(proposal.text_changes);t.memory_session.changed(text.iso_key)
            if proposal.executable is not None and proposal.executable!=target.executable:
                # Names/colours that open a head category also patch the executable.
                from koctool.projects.file_replacement import FileReplacement
                key_exe=target.executable_key;t.memory_session.begin(key_exe)
                t.app.replaced_files[key_exe]=FileReplacement(proposal.executable)
                target.executable=proposal.executable;t.memory_session.changed(key_exe)
            if numbers:
                t.memory_session.begin(target.iso_key)
                t.app.archive_edits[target.iso_key]=ArchiveEdit(target.document,changes,target.game,None,target.baseline)
                t.app.replaced_files[target.iso_key]=plan
                if hasattr(t,'part_layout'):
                    t.part_layout.record_assets(key,target.iso_key,target.replacements,changes)
                target.install(changes);t.memory_session.changed(target.iso_key)
            t.snapshot=t._project_token()
            if proposal.head_flags and getattr(t,'current_key',None) and hasattr(t,'records'):
                # Imported models can change the capability cached in the
                # current wrestler's Match/Entrance appearance flags.
                t.records.refresh({ref.file for ref in proposal.head_flags if ref.kind in ('saved_head_glasses','saved_head_palette')})
                current=t.records.selection(t.records.by_key[t.current_key])
                t.selection.head_flags=current.head_flags
                t._sync_parts()
            if (proposal.colours or proposal.head_flags) and hasattr(t,'part_layout'):
                from koctool.model.part_preview import preview_selection
                t.selection=preview_selection(target,state,state.active,state.choices[state.active])
            if (proposal.colours or proposal.names or proposal.head_flags) and hasattr(t,'part_layout'):t.part_layout.refresh()
            explorer=getattr(t.app,'iso_tool_window',None)
            if explorer and explorer.window.winfo_exists():explorer.refresh_highlighting();explorer._update_replacement_status()
            models=sum(target.files[n-1].asset_type.family=='model' for n in numbers)
            textures=sum(target.files[n-1].asset_type.family=='texture' for n in numbers)
            notice=f'Imported {models} model(s) and {textures} texture file(s)'
            if proposal.colours:notice+=' with Default color presets'
            if proposal.names:notice+=' and part name'
            if proposal.normalized_vertex_colours:notice+='; near-white vertex tints normalized (at most 2/255 RGB)'
            t._request_frame(notice=notice)
            if hasattr(t,'changes'):t.changes.queue()
            self._import_completed(notice)
        self.jobs.submit(lambda:prepare_import(target,target_result,source,source_result,progress=progress.put,**options),ready,self._failed)

    def import_name(self):
        if self.busy or not self.result or self.frame_pending:return
        try:self._destination_ok()
        except ValueError as exc:self._failed(exc);return
        source=self.result['state'];cat=self.import_layout.target_cat;t=self.target
        index=self.target_result['state'].choices.get(cat)
        if index is None:self._failed(ValueError('Select the destination part before importing its name.'));return
        name=self.assets.category(source.active)[source.choices[source.active]]['name']
        text=t.assets.text
        if hasattr(t,'part_layout'):
            layout=t.part_layout;ref=layout.catalogue.part(cat,index)
            layout.remember_default(ref)
        self.busy=True;self._pending_change=True;self.import_layout.set_enabled(False)
        self._start_import_progress('Importing the selected part name…')
        def ready(proposal):
            self._finish_import_progress();self.busy=False;self._pending_change=False
            try:self._destination_ok()
            except ValueError as exc:self._failed(exc);return
            changes,plan=proposal;t.memory_session.begin(text.iso_key)
            t.app.archive_edits[text.iso_key]=ArchiveEdit(text.document,changes,text.game,None,text.baseline)
            t.app.replaced_files[text.iso_key]=plan;text.install(changes)
            t.assets._scenes.clear();t.snapshot=t._project_token();t.memory_session.changed(text.iso_key)
            if hasattr(t,'part_layout'):t.part_layout.refresh()
            explorer=getattr(t.app,'iso_tool_window',None)
            if explorer and explorer.window.winfo_exists():explorer.refresh_highlighting();explorer._update_replacement_status()
            notice='Imported part name. Save Changes keeps it in the project session.'
            t.status.set(notice)
            self._import_completed(notice)
        self.jobs.submit(lambda:text.stage_name(cat,index,name),ready,self._failed)

    def _import_completed(self,notice):
        self.close()

    def _failed(self,exc):
        self._finish_loading_progress()
        super()._failed(exc)
        if not self.closed:self.import_layout.set_enabled(self.result is not None and not getattr(self,'frame_pending',False))

    def close(self):
        self._finish_loading_progress()
        timer=getattr(self,'_progress_timer',None)
        if timer is not None:
            self.window.after_cancel(timer);self._progress_timer=None
        if not self.closed:self.import_layout.close()
        super().close()
