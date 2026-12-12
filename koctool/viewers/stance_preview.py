"""Continuous stance playback without replacing the editor's preview widgets."""
import time
from threading import Event
from koctool.ui.jobs import BackgroundJobs
from koctool.model.wrestler_import import Source,snapshot


def stop_stance(owner,*,restore=False):
    player=getattr(owner,'stance_preview',None)
    if player:player.close(restore=restore)


def prepare_stance(owner,assets,result,cancelled,cached):
    from koctool.model.stance_preview import stance_clip
    from koctool.model.move_pose import MovePose
    state=result['state'];key=(id(assets),getattr(owner.app,'_change_revision',0),state.choices.get(1,0))
    source=Source(snapshot(assets),str(owner.project_iso),dict(owner.app.archive_edits),dict(owner.app.replaced_files))
    clip=cached.get(key) or stance_clip(source,state)
    if cancelled.is_set():return None
    motion=clip.motion();pose=MovePose(result['scene'],motion,clip.legacy)
    return clip,motion,pose,pose.at(0)


class StancePreview:
    def __init__(self,owner,result,assets,*,prepared=None):
        stop_stance(owner)
        self.owner=owner;self.viewer=owner.viewer;self.closed=False;self.timer=None;self.pose=None
        owner.stance_preview=self;self.cancelled=Event();self.jobs=BackgroundJobs(owner.window)
        self.result=result;state=result['state']
        key=(id(assets),getattr(owner.app,'_change_revision',0),state.choices.get(1,0))
        cached=getattr(owner,'_stance_motion_cache',{})
        def work():return prepare_stance(owner,assets,result,self.cancelled,cached)
        def ready(data):
            if self.closed or data is None:return
            clip,self.motion,self.pose,geometry=data
            owner._stance_motion_cache={key:clip}
            v=self.viewer;v.animation_preview=True;v.horizontal_camera=True;v.animation_scene=object()
            v.animation_extents=None;v.pan_x=v.pan_y=0;v.geometry_cache=geometry
            self.started=time.perf_counter();self.tick()
        def failed(error):
            if not self.closed:owner.status.set('Stance preview: '+str(error))
        if prepared:ready(prepared)
        else:self.jobs.submit(work,ready,failed)

    def tick(self):
        self.timer=None
        if self.closed:return
        started=time.perf_counter()
        visible=self.viewer.view_widget.winfo_viewable()
        if visible:
            frame=((started-self.started)*60)%max(1,self.motion.last_frame)
            self.viewer.geometry_cache=self.pose.at(frame);self.viewer.queue_redraw()
        self.timer=self.owner.window.after(max(5,round(1000/60-(time.perf_counter()-started)*1000)) if visible else 250,self.tick)

    def close(self,*,restore=False):
        if self.closed:return
        self.closed=True;self.cancelled.set();self.jobs.close()
        if self.timer is not None:self.owner.window.after_cancel(self.timer)
        self.viewer.animation_preview=False;self.viewer.horizontal_camera=False;self.viewer.animation_scene=None
        if restore:
            self.viewer.geometry_cache=self.result['scene']['geometry_cache'];self.viewer.queue_redraw()
        if getattr(self.owner,'stance_preview',None) is self:self.owner.stance_preview=None
