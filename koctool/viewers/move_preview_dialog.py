"""Native motion playback in the editor's existing model preview frame."""
import copy
import time
from pathlib import Path
from threading import Event
from collections import OrderedDict
import tkinter as tk
from tkinter import ttk,filedialog
from koctool.ui.jobs import BackgroundJobs
from koctool.ui.loading import EditorLoading
from koctool.model.wrestler_import import Source,snapshot
from koctool.model.move_preview import clips
from koctool.model.move_sequence import MoveSequence
from koctool.codecs.motion import convert_motion


class MovePreviewDialog(EditorLoading):
    def __init__(self,editor,index,value,values,name,*,selector=None,owner=None,autoplay=False):
        owner=owner or editor
        existing=getattr(owner,'move_preview',None)
        previous=getattr(existing,'previous_result',getattr(owner,'result',None))
        if existing and not existing.closed:existing.close(restore=False)
        self.autoplay=autoplay;self.sequence=None;self.name=name
        self.closed=False;self.playing=False;self.timer=None;self.pose=None;self.items=();self.updating=False
        self.cancelled=Event();self.editor=editor;self.owner=owner;owner.move_preview=self
        self.transport=None;self.audio_loop=0
        self.generation=0;self.cache=OrderedDict();self.assembly_cache={};self.scene_key=None
        self.window=w=owner.window;self.viewer=owner.viewer
        self.previous_result=previous;self.previous_animation=getattr(self.viewer,'animation_preview',False)
        self.previous_zoom=self.viewer.zoom_level
        # A pending rest-pose job must not replace the animation after it loads.
        if hasattr(owner,'cancelled'):owner.cancelled.set();owner.serial+=1;owner.frame_pending=False
        owner._finish_loading_progress()
        parent=getattr(owner,'preview_panel',None) or owner.part_layout.preview_host
        body=self.controls=ttk.Frame(parent,padding=(6,8));body.pack(side='bottom',fill='x',before=owner.model_host)
        self.title=ttk.Label(body,text=name,font=('Segoe UI',10,'bold'))
        self.title.pack(anchor='w',pady=(0,4))
        self.status=tk.StringVar(w,'')
        status_host=ttk.Frame(body,height=36);status_host.pack(side='bottom',fill='x',pady=(6,0));status_host.pack_propagate(False)
        status=ttk.Label(status_host,textvariable=self.status,wraplength=350);status.pack(fill='both',expand=True)
        body.bind('<Configure>',lambda event:status.configure(wraplength=max(150,event.width-12)))
        export=ttk.Frame(body);export.pack(side='bottom',fill='x',pady=(6,0))
        self.target=ttk.Combobox(export,state='readonly',values=('KOC Red','KOC Green','KOC2'),width=10);self.target.pack(side='left')
        self.target.current(0 if editor.records.modern else 2)
        self.export_button=ttk.Button(export,text='Export Animation...',command=self.export,state='disabled');self.export_button.pack(side='left',padx=4)
        timeline=ttk.Frame(body);timeline.pack(side='bottom',fill='x',pady=(6,0))
        self.frame=tk.DoubleVar(w,0);self.slider=ttk.Scale(timeline,variable=self.frame,from_=0,to=1,command=self.scrub)
        self.slider.pack(side='left',fill='x',expand=True,padx=(0,6))
        self.frame_label=ttk.Label(timeline,text='Frame 0',width=18);self.frame_label.pack(side='right')
        controls=ttk.Frame(body);controls.pack(side='bottom',fill='x',pady=(6,0))
        self.play_button=ttk.Button(controls,text='Play',width=6,command=self.toggle,state='disabled');self.play_button.pack(side='left')
        self.stop_button=ttk.Button(controls,text='Stop',width=6,command=self.stop,state='disabled');self.stop_button.pack(side='left',padx=6)
        ttk.Button(controls,text='Reset camera',command=self.viewer.zoom_reset).pack(side='right')
        self.loop=tk.BooleanVar(w,True);ttk.Checkbutton(controls,text='Loop',variable=self.loop).pack(side='left')
        self.participants=ttk.Label(body,text='');self.participants.pack(anchor='w',pady=(0,4))
        self.choice=ttk.Combobox(export,state='disabled',width=23);self.choice.pack(side='left',fill='x',expand=True,padx=4)
        self.viewer.animation_preview=True;self.viewer.horizontal_camera=True
        self.viewer.pan_x=self.viewer.pan_y=0
        self.jobs=BackgroundJobs(w)
        self.load(editor,index,value,values,name,selector=selector,autoplay=autoplay)

    def clear(self):
        """Cancel pending work immediately, retaining the viewport and controls."""
        self._finish_loading_progress()
        self.pause();self.cancelled.set();self.generation+=1
        if self.transport:self.transport.stop();self.transport=None
        self.sequence=None;self.items=();self.catalogue_selector=None
        self.play_button.state(['disabled']);self.stop_button.state(['disabled']);self.export_button.state(['disabled'])
        self.choice.configure(state='disabled')

    def load(self,editor,index,value,values,name,*,selector=None,autoplay=False):
        self.clear();self.editor=editor;self.name=name;self.autoplay=autoplay
        self.cancelled=Event();generation=self.generation
        self.title.configure(text=name);self.status.set('')
        owner=self.owner
        stance=getattr(owner,'stance_preview',None)
        if stance:stance.close()
        self.viewer.animation_preview=True;self.viewer.horizontal_camera=True
        self.viewer.pose_control(None,False,False)
        if hasattr(owner,'cancelled'):owner.cancelled.set();owner.serial+=1;owner.frame_pending=False
        owner._finish_loading_progress()
        values={key:int(value) for key,value in values.items()}
        assets=snapshot(editor.assets)
        source=Source(assets,str(getattr(editor,'project_iso',editor.app.current_iso_path)),dict(editor.app.archive_edits),dict(editor.app.replaced_files))
        state=copy.deepcopy(editor.selection);state.active=4
        cancelled=self.cancelled
        cache_key=(id(editor.assets),getattr(editor.app,'_change_revision',0),repr(state))
        self.cache_key=cache_key
        key=(cache_key,index,value,tuple(sorted(values.items())),selector)
        if key in self.cache:
            result=self.cache.pop(key);self.cache[key]=result;self.loaded(result);return
        self._start_loading_progress(name,title='Loading Move Preview')
        cached=getattr(owner,'_move_actor_cache',(None,{}))
        cached_results=dict(cached[1]) if cached[0]==cache_key else {}
        def work():
            from koctool.model.wrestler_records import WrestlerRecords
            from koctool.model.edit_assembly import prepare_complete
            records=WrestlerRecords(assets);details=records.details
            items,warning=clips(source,details,index,value,values,selector=selector)
            if cancelled.is_set():return None
            if not items:raise ValueError('No direct animation clips were found for this move.')
            actors=sorted({c.actor or 0 for c in items if not c.auxiliary})
            results={}
            for actor in actors:
                if cancelled.is_set():return None
                from koctool.model.move_preview_actors import actor_selection
                actor_state=state if actor==0 else actor_selection(records,actor)
                actor_state.active=4
                results[actor]=cached_results.get(actor) or prepare_complete(assets,actor_state,cancelled)
                if results[actor] is None:return None
            motions=tuple(c.motion() for c in items)
            assembly_key=tuple((actor,id(r['scene'])) for actor,r in results.items())
            assembly=self.assembly_cache.get(assembly_key)
            sequence=MoveSequence(items,motions,results,cancelled=cancelled,assembly=assembly)
            if cancelled.is_set():return None
            if any(c.auxiliary for c in items):warning+=' Separate prop animations are not displayed.'
            from koctool.model.move_preview_audio import prepare_voice_track
            try:audio=prepare_voice_track(source,details,sequence,index,values,cancelled)
            except (ValueError,OSError,IndexError) as error:audio=None;warning+=' Voice preview: '+str(error)
            return items,warning,sequence,motions,results,audio
        def ready(result):
            if self.closed or generation!=self.generation or result is None:return
            self.cache[key]=result
            while len(self.cache)>8:self.cache.popitem(last=False)
            self.loaded(result)
        self.jobs.submit(work,ready,lambda error:self.failed(error) if generation==self.generation else None)

    def loaded(self,result):
        self._finish_loading_progress()
        if self.closed or result is None:return
        self.items,self.warning,self.sequence,self.motions,actors,audio=result
        if audio:
            from koctool.viewers.ArchivePreview import PCMTransport
            self.transport=PCMTransport(*audio[:2])
        previous=getattr(self.owner,'_move_actor_cache',(None,{}))
        retained=dict(previous[1]) if previous[0]==self.cache_key else {}
        retained.update(actors);self.owner._move_actor_cache=(self.cache_key,retained)
        self.result=self.sequence.result;self.pose=self.sequence
        scene_key=tuple((actor,id(r['scene'])) for actor,r in actors.items())
        same_scene=scene_key==self.scene_key
        self.scene_key=scene_key
        self.assembly_cache[scene_key]=(self.result,self.sequence.maps)
        if len(self.assembly_cache)>4:self.assembly_cache.pop(next(iter(self.assembly_cache)))
        self.viewer.animation_preview=True
        if not same_scene:self.viewer.animation_scene=object()
        self.choice.configure(values=[c.label for c in self.items],state='readonly');self.choice.current(0)
        layout=getattr(self.owner,'part_layout',None)
        if layout:layout.show_model(True)
        if not same_scene:
            display=dict(self.result,scene=dict(self.result['scene'],geometry_cache=self.sequence.at(0)))
            self.viewer.show_result(display,True,preserve_view=True)
        self.viewer.scene_center=self.sequence.center;self.viewer.scene_radius=self.sequence.radius
        self.viewer.animation_extents=self.sequence.extents
        self.viewer._fit_rotation=(self.viewer.rot_x,self.viewer.rot_y)
        if not same_scene:self.viewer.zoom_reset(redraw=False)
        self.export_button.state(['!disabled']);self.play_button.state(['!disabled']);self.stop_button.state(['!disabled'])
        count=len(self.sequence.actors);labels=' / '.join(f'P{a+1}' for a in self.sequence.actors)
        self.participants.configure(text=f'{count} {"person" if count==1 else "people"} | {labels} | {len(self.sequence.poses)} animations')
        self.owner.status.set(f'{self.name} - {count} {"person" if count==1 else "people"} - {len(self.sequence.poses)} animations')
        self.slider.configure(to=self.sequence.last_frame)
        self.status.set(self.warning.strip() or 'Select a move to load it. Double-click Default Text or press Play to preview.')
        self.stop()
        if self.autoplay:self.toggle()

    def failed(self,error):
        self._finish_loading_progress()
        if not self.closed:
            self.status.set(str(error))
            # Never leave a previous wrestler's pose underneath a failed load.
            self.scene_key=None;self.viewer._category_keys=set();self.viewer.queue_redraw()

    def pause(self):
        self.playing=False
        if self.transport and self.transport.playing:self.transport.play_pause()
        if self.timer is not None:self.window.after_cancel(self.timer);self.timer=None
        if self.play_button.winfo_exists():self.play_button.configure(text='Play')

    def show_frame(self):
        if self.closed or self.sequence is None:return
        f=min(self.sequence.last_frame,max(0,self.frame.get()))
        self.viewer.geometry_cache=self.sequence.at(f)
        self.viewer.queue_redraw()
        self.frame_label.configure(text=f'{f:.1f} / {self.sequence.last_frame:g}')

    def scrub(self,value=None):
        if self.updating:return
        self.pause();self.show_frame()

    def stop(self):
        # Stop is playback control, not closing/restoring another editor scene.
        self.pause();self.updating=True;self.frame.set(0);self.updating=False;self.show_frame()

    def start(self):self.stop()  # Compatibility for callers; no Start button.
    def select(self,event=None):self.stop()

    def play(self):
        if self.sequence is None:self.autoplay=True;return
        if not self.playing:self.toggle()

    def toggle(self):
        if self.sequence is None:return
        if self.playing:self.pause();return
        if self.frame.get()>=self.sequence.last_frame:self.frame.set(0)
        self.playing=True;self.play_button.configure(text='Pause')
        self.audio_loop=0
        self.sync_audio(self.frame.get())
        self.started=time.perf_counter();self.start_frame=self.frame.get();self.tick()

    def sync_audio(self,frame):
        if self.transport:
            try:
                self.transport.seek(frame/60)
                if not self.transport.playing:self.transport.play_pause()
            except Exception as error:
                self.transport.stop();self.transport=None
                self.status.set('Voice playback unavailable: '+str(error))

    def tick(self):
        self.timer=None
        if self.closed or not self.playing or self.sequence is None:return
        started=time.perf_counter();f=self.start_frame+(started-self.started)*60
        if f>=self.sequence.last_frame:
            if self.loop.get():
                cycle=int(f/max(1,self.sequence.last_frame));f%=max(1,self.sequence.last_frame)
                if cycle!=self.audio_loop:self.audio_loop=cycle;self.sync_audio(f)
            else:f=self.sequence.last_frame;self.pause()
        self.updating=True;self.frame.set(f);self.updating=False;self.show_frame()
        # Rendering work counts toward the refresh budget, not an extra delay.
        if self.playing:self.timer=self.window.after(max(5,round(1000/60-(time.perf_counter()-started)*1000)),self.tick)

    def export(self):
        i=self.choice.current()
        if not 0<=i<len(self.items):return
        from koctool.model.animation_exchange import FORMATS,export_animation
        clip=self.items[i];target=self.target.get();legacy=self.target.current()!=2;generation=self.generation
        path=filedialog.asksaveasfilename(parent=self.window,title='Export selected animation',defaultextension='.mvs',
            initialfile='animation-'+target.replace(' ','-')+'.mvs',filetypes=(FORMATS[-1],*FORMATS[:-1]))
        if not path:return
        scene=self.sequence.poses[i].scene if i in self.sequence.poses else None
        self.export_button.state(['disabled']);self.status.set('Converting and checking animation...')
        def work():
            if Path(path).suffix.lower()=='.mvs':
                raw,info=convert_motion(clip.raw,source_legacy=clip.legacy,target_legacy=legacy)
                Path(path).write_bytes(raw)
                return f'Exported for {target}: {info.tracks} tracks, {info.frames} frames. Move instructions and metadata are separate from the animation stream.'
            export_animation(path,clip,scene)
            return 'Exported '+Path(path).name
        def ready(message):
            if self.closed or generation!=self.generation:return
            self.export_button.state(['!disabled']);self.status.set(message)
        def failed(exc):
            if not self.closed and generation==self.generation:self.export_button.state(['!disabled']);self.failed(exc)
        self.jobs.submit(work,ready,failed)

    def close(self,*,restore=True):
        if self.closed:return
        self._finish_loading_progress()
        self.pause();self.closed=True;self.cancelled.set();self.jobs.close()
        if self.transport:self.transport.stop();self.transport=None
        self.viewer.animation_preview=self.previous_animation
        self.viewer.horizontal_camera=False
        self.viewer.animation_scene=None;self.viewer.animation_extents=None
        if restore and self.previous_result is not None and self.owner is self.editor:
            self.viewer.show_result(self.previous_result,getattr(self.owner,'whole',None).get() if hasattr(self.owner,'whole') else True,preserve_view=True)
        self.viewer.zoom_level=self.previous_zoom;self.viewer._update_status_zoom()
        self.controls.destroy();self.cache.clear();self.assembly_cache.clear()
        self.status=None;self.frame=None;self.loop=None  # Release Tcl variables on the UI thread.
        if getattr(self.owner,'move_preview',None) is self:self.owner.move_preview=None
        if restore and not self.items and self.owner is self.editor:self.owner._request_frame()
        elif restore and hasattr(self.owner,'part_layout'):self.owner.part_layout.show_model(False)


def catalogue_preview(panel,*,autoplay=False):
    from types import SimpleNamespace
    from koctool.model.wrestler_records import WrestlerRecords
    from koctool.model.move_preview import name_selector
    names=panel.names;layout=panel.layout;e=layout.e
    selected=names.table.selection()
    if not selected:return
    row=names.items.get(selected[0])
    if row is None or row.ref is None:return
    try:
        selector=name_selector(layout.catalogue,row.ref)
        current=getattr(e,'move_preview',None)
        if current and not current.closed and getattr(current,'catalogue_selector',None)==selector:
            if autoplay:current.play()
            return current
        context_key=(id(e.assets),getattr(e.app,'_change_revision',0))
        cached=getattr(e,'_move_catalogue_context',(None,None))
        if cached[0]==context_key:context=cached[1]
        else:
            records=WrestlerRecords(e.assets)
            from koctool.model.move_preview_actors import actor_selection
            context=SimpleNamespace(window=e.window,assets=e.assets,app=e.app,records=records,selection=actor_selection(records,0),project_iso=e.project_iso)
            e._move_catalogue_context=(context_key,context)
        name=layout.drafts.get(row.ref,layout.catalogue.read(row.ref))
        if current and not current.closed:
            current.load(context,0,0,{},name,selector=selector,autoplay=autoplay);preview=current
        else:preview=MovePreviewDialog(context,0,0,{},name,selector=selector,owner=e,autoplay=autoplay)
        preview.catalogue_selector=selector
        return preview
    except (ValueError,IndexError,KeyError,StopIteration) as exc:
        e.viewer._category_keys=set();e.viewer.queue_redraw();e.status.set(str(exc))
