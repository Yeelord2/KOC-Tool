"""Native .mot playback embedded in Archive Explorer's preview area."""
import threading
import time
import tkinter as tk
from tkinter import ttk


_PREPARE_LOCK = threading.RLock()


class _SharedContext:
    """Opened assets and preview actor for one project state, shared by every
    MotionPreviewSource (new Archive Explorer windows, project reloads) until
    the ISO file or the project's edit objects change. Holds one context."""
    lock = threading.Lock()
    key = None
    holders = ()
    assets = actor = None

    @classmethod
    def lookup(cls, path, edits, files):
        from pathlib import Path
        try:
            stat = Path(path).stat()
            key = (str(Path(path).resolve()).casefold(), stat.st_size, stat.st_mtime_ns,
                   tuple(sorted(edits)), tuple(sorted(files)))
        except OSError:
            return None, None
        # Edit/file objects are compared by identity: any project change
        # replaces them, so the token never matches stale assets.
        holders = tuple(edits[k] for k in sorted(edits)) + tuple(files[k] for k in sorted(files))
        with cls.lock:
            if cls.key == key and len(cls.holders) == len(holders) and all(a is b for a, b in zip(cls.holders, holders)):
                return key, (cls.assets, cls.actor)
        return key, None

    @classmethod
    def store(cls, key, edits, files, assets, actor):
        if key is None:
            return
        with cls.lock:
            cls.key = key
            cls.holders = tuple(edits[k] for k in sorted(edits)) + tuple(files[k] for k in sorted(files))
            cls.assets, cls.actor = assets, actor


class MotionPreviewSource:
    """A frozen project context; lazy model loading runs only on preview workers."""
    def __init__(self, path, edits, files):
        self.path, self.edits, self.files = path, dict(edits), dict(files)
        self.assets = self.actor = None
        # Shared assets are mutable (scene caches), so every source serialises
        # preparation on one lock.
        self.lock = _PREPARE_LOCK
        self._shared_key = None

    def prepare(self, raw, cancelled):
        from koctool.model.edit_mode_assets import EditModeAssets
        from koctool.model.move_preview import Clip
        from koctool.model.move_sequence import MoveSequence
        with self.lock:
            if cancelled.is_set():return None
            if self.assets is None:
                self._shared_key, shared = _SharedContext.lookup(self.path, self.edits, self.files)
                if shared is not None:
                    self.assets, self.actor = shared
                else:
                    self.assets = EditModeAssets.open(self.path,self.edits,self.files,include_presets=False)
                    _SharedContext.store(self._shared_key, self.edits, self.files, self.assets, None)
            legacy = self.assets.profile != 'SLPM_656.02'
            clip = Clip('Archive animation',raw,legacy,0)
            motion = clip.motion(); count = len(clip.tracks())
            if cancelled.is_set():return None
            if count == 10 or legacy and count == 17:
                from koctool.model.prop_animation import prepare
                return prepare(self.assets,motion,legacy,13,cancelled)
            if count not in (52,53):
                raise ValueError(f'This {count}-track animation has no verified preview skeleton.')
            if self.actor is None:
                from koctool.model.move_preview_actors import actor_selection
                from koctool.model.wrestler_records import WrestlerRecords
                from koctool.model.edit_assembly import prepare_complete
                actor = prepare_complete(self.assets,actor_selection(WrestlerRecords(self.assets),0),cancelled)
                if cancelled.is_set() or actor is None:return None
                self.actor = actor
                _SharedContext.store(self._shared_key, self.edits, self.files, self.assets, actor)
            return MoveSequence((clip,),(motion,),{0:self.actor},cancelled=cancelled)


class ArchiveMotionPlayer:
    def __init__(self,parent):
        from koctool.viewers.EditModeViewer import PartViewport
        self.parent=parent;self.sequence=None;self.timer=None;self.playing=False;self.closed=False;self.updating=False
        controls=ttk.Frame(parent);controls.pack(side='bottom',fill='x',pady=6)
        self.play=ttk.Button(controls,text='Play',command=self.toggle);self.play.pack(side='left')
        ttk.Button(controls,text='Stop',command=self.stop).pack(side='left',padx=5)
        self.loop=tk.BooleanVar(parent,True);ttk.Checkbutton(controls,text='Loop',variable=self.loop).pack(side='left')
        timeline=ttk.Frame(parent);timeline.pack(side='bottom',fill='x')
        self.frame=tk.DoubleVar(parent,0)
        self.clock=ttk.Label(timeline,text='Frame 0 / 0',width=20);self.clock.pack(side='right')
        self.slider=ttk.Scale(timeline,from_=0,to=1,variable=self.frame,command=self.scrub);self.slider.pack(fill='x',expand=True)
        self.host=ttk.Frame(parent);self.host.pack(fill='both',expand=True)
        self.layers=ttk.Frame(parent)
        self.viewer=PartViewport(self.host,self.layers,isolated=True)
        self.viewer.horizontal_camera=True
        self.viewer.viewport_container.configure(width=1,height=1)

    def load(self,sequence):
        self.pause();self.sequence=sequence
        v=self.viewer;v.animation_preview=True;v.horizontal_camera=True;v.animation_scene=object()
        display=dict(sequence.result,scene=dict(sequence.result['scene'],geometry_cache=sequence.at(0)))
        v.show_result(display,True,preserve_view=True)
        v.scene_center=sequence.center;v.scene_radius=sequence.radius;v.animation_extents=sequence.extents;v.zoom_reset()
        self.slider.configure(to=sequence.last_frame)
        self.set_frame(0)

    def set_frame(self,frame):
        self.updating=True
        try:self.frame.set(frame)
        finally:self.updating=False
        if self.sequence:
            self.viewer.geometry_cache=self.sequence.at(frame);self.viewer.queue_redraw()
            self.clock.configure(text=f'Frame {frame:.1f} / {self.sequence.last_frame:g}')

    def scrub(self,value=None):
        if not self.updating:
            self.pause();self.set_frame(self.frame.get())

    def toggle(self):
        if self.playing:self.pause();return
        if self.sequence is None:return
        if self.frame.get()>=self.sequence.last_frame:self.set_frame(0)
        self.started=time.perf_counter();self.start_frame=self.frame.get()
        self.playing=True;self.play.configure(text='Pause');self.tick()

    def tick(self):
        self.timer=None
        if self.closed or not self.playing:return
        started=time.perf_counter();frame=self.start_frame+(started-self.started)*60
        end=self.sequence.last_frame
        if frame>end:
            if self.loop.get():frame%=max(1,end)
            else:self.set_frame(end);self.pause();return
        self.set_frame(frame)
        self.timer=self.parent.after(max(5,round(1000/60-(time.perf_counter()-started)*1000)),self.tick)

    def pause(self):
        self.playing=False
        if self.timer is not None:self.parent.after_cancel(self.timer);self.timer=None
        self.play.configure(text='Play')

    def stop(self):
        self.pause();self.set_frame(0)

    def close(self):
        if self.closed:return
        self.pause();self.closed=True;self.sequence=None;self.viewer.dispose()
        self.frame=self.loop=None
