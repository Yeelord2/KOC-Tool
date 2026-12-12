"""Weighted MDL joint posing using the games' stack hierarchy and motion mapping.

II EE 2925A8 applies tracks 0..37 to body joints 1..38 and tracks 38..52
to head joints 1..15. 293EE8 composes local translation, positive-Y, negative-X and negative-Z rotations;
the MDL +4 pop count defines the tree. Geometry is already in bind space. VU1 program 3237B0 blends the current
and parent transforms around MDL +30/+40 pivots, using UV vector W.
"""
import struct
import numpy as np
from koctool.codecs.motion import rotation_tracks
from koctool.model.model_render import unit_vectors

AXES=np.diag((1.,-1.,-1.))

# Native body joints 3..6 / 7..10 and 13..25 / 26..38 exchange sides.
# II EE 2924D8; Red 1103E8; Green 110880. Head joints keep their indices.
MIRROR_TRACKS=np.arange(53)
MIRROR_TRACKS[2:6],MIRROR_TRACKS[6:10]=np.arange(6,10),np.arange(2,6)
MIRROR_TRACKS[12:25],MIRROR_TRACKS[25:38]=np.arange(25,38),np.arange(12,25)
MIRROR_TRACKS.flags.writeable=False


def mirrored_angles(angles):
    """Mirror the sampled pose without reflecting the mesh or its textures."""
    return angles[MIRROR_TRACKS]*np.array((1.,-1.,-1.))


def rotation(angles):
    x,y,z=angles;cx,cy,cz=np.cos(angles);sx,sy,sz=np.sin(angles)
    rx=np.array(((1,0,0),(0,cx,sx),(0,-sx,cx)))
    ry=np.array(((cy,0,sy),(0,1,0),(-sy,0,cy)))
    rz=np.array(((cz,sz,0),(-sz,cz,0),(0,0,1)))
    return ry@rx@rz


def rotations(angles):
    """Batch the native Ry * Rx(-x) * Rz(-z) order for every joint."""
    cx,cy,cz=np.cos(angles).T;sx,sy,sz=np.sin(angles).T
    result=np.empty((len(angles),3,3))
    result[:,0,0]=cy*cz+sy*sx*sz;result[:,0,1]=cy*sz-sy*sx*cz;result[:,0,2]=sy*cx
    result[:,1,0]=-cx*sz;result[:,1,1]=cx*cz;result[:,1,2]=sx
    result[:,2,0]=-sy*cz+cy*sx*sz;result[:,2,1]=-sy*sz-cy*sx*cz;result[:,2,2]=cy*cx
    return result


class TrackSampler:
    """Sample all tracks in one array operation, preserving native key order."""
    def __init__(self,tracks):
        n=max(len(t.frames)-1 for t in tracks);shape=(len(tracks),max(1,n))
        self.start=np.full(shape,np.inf);self.end=np.full(shape,-np.inf)
        self.angles=np.zeros((*shape,3));self.delta=np.zeros((*shape,3))
        self.first=np.array([t.angles[0] for t in tracks]);self.last=np.array([t.angles[-1] for t in tracks])
        self.first_frame=np.array([t.frames[0] for t in tracks]);self.rows=np.arange(len(tracks))
        for i,t in enumerate(tracks):
            count=len(t.frames)-1
            self.start[i,:count]=t.frames[:-1];self.end[i,:count]=t.frames[1:]
            self.angles[i,:count]=t.angles[:-1];d=t.angles[1:]-t.angles[:-1]
            d=np.where(d < -np.pi,d+2*np.pi,d);d=np.where(d > np.pi,d-2*np.pi,d)
            self.delta[i,:count]=d
        self.valid=self.end>self.start

    def at(self,frame):
        matches=(self.start<=frame)&(frame<=self.end)&self.valid
        index=matches.argmax(axis=1);start=self.start[self.rows,index];end=self.end[self.rows,index]
        t=np.divide(frame-start,end-start,out=np.zeros(len(index)),where=np.isfinite(start)&(end>start))
        result=self.angles[self.rows,index]+t[:,None]*self.delta[self.rows,index]
        result[~matches.any(axis=1)]=self.last[~matches.any(axis=1)]
        result[frame<=self.first_frame]=self.first[frame<=self.first_frame]
        return result


def component_binding(scene,shift,label):
    data=scene['model_data'];stack=[];parents=[];local=[];world=[];parent_world=[];angles=[]
    for i,chunk in enumerate(scene['chunks']):
        p=chunk['offset'];pop=struct.unpack_from('<I',data,p+4)[0]
        parents.append(stack[-1] if stack else -1)
        local.append(struct.unpack_from('<3f',data,p+0x10))
        angles.append(struct.unpack_from('<3f',data,p+0x20))
        world.append(struct.unpack_from('<3f',data,p+0x30))
        parent_world.append(struct.unpack_from('<3f',data,p+0x40))
        stack.append(i)
        if pop>len(stack):raise ValueError('The model has an invalid joint hierarchy.')
        if pop:del stack[-pop:]
    return dict(parents=tuple(parents),local=np.asarray(local),world=np.asarray(world),
                parent_world=np.asarray(parent_world),angles=np.asarray(angles),shift=np.asarray(shift),blocks={},label=label)


def matrices(binding,tracks,frame,offset=0,root=None,attachment=None,*,sampled=None):
    if sampled is not None:
        local=np.tile(np.eye(4),(len(binding['parents']),1,1));local[:,:3,3]=binding['local']
        local[:,:3,:3]=rotations(binding['angles'])
        count=38 if offset==0 else 15;local[1:count+1,:3,:3]=sampled[offset:offset+count]
        if root is not None:local[1,:3,3]=root+(0.,binding['local'][1,1],0.)
        for i,parent in enumerate(binding['parents']):
            if parent>=0:local[i]=local[parent]@local[i]
            elif attachment is not None:local[i]=attachment@local[i]
        return local
    result=[]
    for i,parent in enumerate(binding['parents']):
        angle=tracks[offset+i-1].at(frame) if 1<=i<= (38 if offset==0 else 15) else binding['angles'][i]
        m=np.eye(4);m[:3,:3]=rotation(angle);m[:3,3]=binding['local'][i]
        if root is not None and i==1:m[:3,3]=root+(0.,binding['local'][i,1],0.)
        m=(result[parent] if parent>=0 else attachment if attachment is not None else np.eye(4))@m
        result.append(m)
    return result


class MovePose:
    def __init__(self,scene,motion,legacy):
        self.scene=scene;self.motion=motion;self.tracks=rotation_tracks(motion,legacy=legacy)
        if len(self.tracks) not in (52,53):
            raise ValueError(f'This clip has {len(self.tracks)} tracks; full wrestler playback requires 53.')
        self.components=scene.get('animation_components',{})
        if 'Body' not in self.components or 'Head' not in self.components:
            raise ValueError('The preview requires a complete wrestler model.')
        if len(self.components['Body']['parents'])!=40 or len(self.components['Head']['parents'])<16:
            raise ValueError('This model uses an unsupported joint layout.')

        if len(self.tracks)==52:
            # Retail II IDs 0044/0045 end one head track early. Keep the
            # absent final joint in its native bind pose; never read past EOF.
            from koctool.codecs.motion import RotationTrack
            self.tracks=(*self.tracks,RotationTrack(np.array((0,motion.last_frame)),
                np.tile(self.components['Head']['angles'][15],(2,1))))
        self.sampler=TrackSampler(self.tracks)
        self.packed={}
        for label,binding in self.components.items():
            sources=[scene['geometry_cache'][i] for i in binding['blocks']]
            lengths=[len(g['vertices']) for g in sources];ends=np.cumsum([0,*lengths])
            joints=np.repeat(list(binding['blocks'].values()),lengths)
            faces=np.concatenate([np.asarray(g['faces'],dtype='int32').reshape(-1,3)+a
                                  for g,a in zip(sources,ends)])
            face_ends=np.cumsum([0,*[len(g['faces']) for g in sources]])
            vertices=np.concatenate([g['vertices'] for g in sources])
            normals=np.concatenate([g['normals'] for g in sources])
            skeletal=label=='Head' or len(binding['parents'])==40
            if skeletal:
                pivots=binding['world'][joints]@AXES+binding['shift']
                parent_pivots=binding['parent_world'][joints]@AXES+binding['shift']
            else:
                attachment=binding.get('attachment')
                if attachment is None:raise ValueError(f'{label} has no verified animation attachment.')
                pivots=self.components['Body']['world'][self.components['Body']['parents'][attachment]]@AXES
                parent_pivots=pivots
            weight=np.concatenate([g['skin_weights'] for g in sources])[:,None]
            if not skeletal:weight=np.ones_like(weight)
            weighted=np.empty((len(vertices),2,8),dtype='float32')
            weighted[:,0,:3]=(vertices-pivots)*weight;weighted[:,0,3:4]=weight
            weighted[:,0,4:7]=(vertices-parent_pivots)*(1-weight);weighted[:,0,7:8]=1-weight
            weighted[:,1,:3]=normals*weight;weighted[:,1,3]=0
            weighted[:,1,4:7]=normals*(1-weight);weighted[:,1,7]=0
            groups=[]
            for joint in np.unique(joints):
                indices=np.flatnonzero(joints==joint)
                groups.append((joint,indices,weighted[indices].reshape(-1,8)))
            self.packed[label]=(sources,ends,face_ends,faces,groups,len(vertices))

    def at(self,frame,*,world=None,origin=None,mirror=False):
        # Batch all vertices of a component. Hundreds of tiny per-strip matrix
        # operations previously kept paired previews well below the display rate.
        body=self.components['Body'];root=self.motion.at(frame);angles=self.sampler.at(frame)
        if mirror:
            angles=mirrored_angles(angles)
            root=root*np.array((-1.,1.,1.))
        sampled=rotations(angles)
        transforms=matrices(body,self.tracks,frame,root=root,sampled=sampled)
        head=self.components['Head'];attach=transforms[12].copy()
        attach[:3,3]+=attach[:3,:3]@(head['shift']@AXES-body['world'][12])
        head_matrices=matrices(head,self.tracks,frame,38,attachment=attach,sampled=sampled)
        output={}
        for label,binding in self.components.items():
            skeletal=label=='Head' or len(binding['parents'])==40
            if label=='Body':posed=transforms
            elif label=='Head':posed=head_matrices
            elif skeletal:posed=matrices(binding,self.tracks,frame,root=root,sampled=sampled)
            else:posed=[transforms[body['parents'][binding['attachment']]]]*len(binding['parents'])
            sources,ends,face_ends,faces,groups,count=self.packed[label]
            posed=np.asarray(posed);rot=AXES@posed[:,:3,:3]@AXES;pos=posed[:,:3,3]@AXES
            if world is not None:rot=world@rot;pos=pos@world.T+origin
            fallback=attach if label=='Head' else np.eye(4)
            fallback_rot=AXES@fallback[:3,:3]@AXES;fallback_pos=fallback[:3,3]@AXES
            if world is not None:fallback_rot=world@fallback_rot;fallback_pos=world@fallback_pos+origin
            transforms8=np.empty((len(pos)+1,4,3),dtype='float32')
            transforms8[:-1,:3]=rot.transpose(0,2,1);transforms8[:-1,3]=pos
            transforms8[-1,:3]=fallback_rot.T;transforms8[-1,3]=fallback_pos
            output_pair=np.empty((count,2,3),dtype='float32')
            for joint,indices,weighted in groups:
                parent=binding['parents'][joint] if skeletal else joint
                matrix=np.concatenate((transforms8[joint],transforms8[parent]))
                output_pair[indices]=(weighted@matrix).reshape(-1,2,3)
            vertices=output_pair[:,0];normals=unit_vectors(output_pair[:,1])
            cross=np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]])
            face_normals=unit_vectors(cross).astype('float32')
            for n,(index,source) in enumerate(zip(binding['blocks'],sources)):
                a,b=ends[n:n+2];fa,fb=face_ends[n:n+2]
                output[index]=dict(source,vertices=vertices[a:b],normals=normals[a:b],face_normals=face_normals[fa:fb])
        return output
