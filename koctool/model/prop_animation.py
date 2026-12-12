"""Native entrance-clothing streams in the animation browser.

II EE 114180 -> 2927E4 maps the ten tracks to joints 1..10 of
entrance shapes 9, 13 and 14 (dispatch table 3A8460). These are shared
shoulder/cape animations, not missing wrestler actors. The standalone
preview uses the authored root path, normally supplied by the wearer
at 1141C0, with the model's native hip height.
"""
from threading import Event
import numpy as np
from koctool.codecs.motion import rotation_tracks
from koctool.model.move_pose import component_binding,TrackSampler,rotations,AXES
from koctool.model.model_render import unit_vectors

# These shapes share the native ten-joint animation mapping in all three games.
PROP_SHAPES=(9,13,14)
CLOTHING_SHAPES=(6,12)


def prepare(assets,motion,legacy,shape=13,cancelled=None):
    from koctool.model.edit_mode import EditSelection
    from koctool.model.part_preview import preview_selection
    tracks=rotation_tracks(motion,legacy=legacy)
    shapes=PROP_SHAPES if len(tracks)==10 else CLOTHING_SHAPES if legacy and len(tracks)==17 else ()
    if not shapes:raise ValueError('This stream does not use an entrance-clothing skeleton.')
    if shape not in shapes:shape=shapes[0]
    state=preview_selection(assets,EditSelection(),16,shape)
    result=assets._prepare_part(state,cancelled or Event())
    if result is None:return None
    result=dict(result,prop_preview=True)
    sequence=PropSequence(result,motion,tracks,cancelled)
    sequence.shapes=shapes;sequence.shape=shape
    sequence.labels=tuple({6:'Hooded gown',9:'Shoulder',12:'Waist cloth',13:'Panther cape',14:'Liger cape'}[s] for s in shapes)
    return sequence


class PropSequence:
    def __init__(self,result,motion,tracks,cancelled=None):
        self.result=result;self.motion=motion;self.last_frame=motion.last_frame
        scene=result['scene'];self.binding=component_binding(scene,(0,0,0),'Entrance prop')
        binding=self.binding
        if len(binding['parents'])!=len(tracks)+1:
            raise ValueError('The selected prop model has a different joint layout.')
        self.sampler=TrackSampler(tracks);self.sources=[]
        for block in scene['blocks']:
            joint=next(c['index'] for c in scene['chunks'] if c['offset']<=block['sig_offset']<c['end'])
            source=scene['geometry_cache'][block['index']];weight=source['skin_weights'][:,None]
            vertices=source['vertices'];normals=source['normals']
            self.sources.append((block['index'],joint,source,
                (vertices-binding['world'][joint]@AXES)*weight,
                (vertices-binding['parent_world'][joint]@AXES)*(1-weight),
                normals*weight,normals*(1-weight),weight))
        bounds=[]
        times=set(np.linspace(0,self.last_frame,9))
        for i in (*motion.values.argmin(axis=0),*motion.values.argmax(axis=0)):times.add(float(motion.frames[i]))
        for frame in sorted(times):
            if cancelled is not None and cancelled.is_set():
                from concurrent.futures import CancelledError
                raise CancelledError()
            for g in self.at(frame).values():bounds.extend((g['vertices'].min(0),g['vertices'].max(0)))
        low,high=np.min(bounds,axis=0),np.max(bounds,axis=0)
        self.center=tuple((low+high)/2);self.extents=(high-low)/2;self.radius=max(.001,float(np.linalg.norm(high-low)/2))

    def at(self,frame):
        binding=self.binding;n=len(binding['parents'])
        matrices=np.tile(np.eye(4),(n,1,1));matrices[:,:3,3]=binding['local']
        matrices[:,:3,:3]=rotations(binding['angles'])
        matrices[1:,:3,:3]=rotations(self.sampler.at(frame))
        matrices[1,:3,3]=self.motion.at(frame)+(0,binding['local'][1,1],0)
        for i,parent in enumerate(binding['parents']):
            if parent>=0:matrices[i]=matrices[parent]@matrices[i]
        rot=AXES@matrices[:,:3,:3]@AXES;pos=matrices[:,:3,3]@AXES;output={}
        for index,joint,source,v,pv,no,pno,w in self.sources:
            parent=binding['parents'][joint]
            pr=rot[parent] if parent>=0 else np.eye(3);pp=pos[parent] if parent>=0 else np.zeros(3)
            vertices=v@rot[joint].T+w*pos[joint]+pv@pr.T+(1-w)*pp
            normals=unit_vectors(no@rot[joint].T+pno@pr.T)
            faces=np.asarray(source['faces'],dtype='int32').reshape(-1,3)
            cross=np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]])
            output[index]=dict(source,vertices=vertices.astype('float32'),normals=normals.astype('float32'),
                face_normals=unit_vectors(cross).astype('float32'),center=tuple((vertices.min(0)+vertices.max(0))/2))
        return output
