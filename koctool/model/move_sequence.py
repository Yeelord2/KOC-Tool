"""Actor-aware, scrub-safe native move sequences for the shared model viewport."""
from dataclasses import dataclass
import struct
import numpy as np
from koctool.model.move_pose import MovePose,rotation,AXES


@dataclass(frozen=True)
class Phase:
    start:float
    end:float
    clips:dict


def phases(items,motions):
    """Play actor queues together without dropping setup or recovery clips.

    II interleaves each phase's actors; Red/Green store complete actor queues.
    Preserve repeated animation IDs in both layouts.
    """
    if items and items[0].legacy:
        queues={}
        for i,c in enumerate(items):
            if not c.auxiliary:queues.setdefault(c.actor or 0,[]).append(i)
        result=[];start=0.
        for n in range(max(map(len,queues.values()),default=0)):
            current={actor:q[n] for actor,q in queues.items() if n<len(q)}
            end=start+max(motions[i].last_frame for i in current.values())
            result.append(Phase(start,end,current));start=end
        return tuple(result)
    result=[];current={};start=0.
    for index,clip in enumerate(items):
        if clip.auxiliary:continue  # Separate prop stream, not a fourth wrestler.
        actor=clip.actor or 0
        if actor in current:
            end=start+max(motions[i].last_frame for i in current.values())
            result.append(Phase(start,end,current));current={};start=end
        current[actor]=index
    if current:result.append(Phase(start,start+max(motions[i].last_frame for i in current.values()),current))
    return tuple(result)


def assemble_actors(results):
    """Namespace model blocks and textures so opponents keep their own outfit."""
    primary=next(iter(results.values()));blocks=[];chunks=[];geometry={};pictures=[];data=bytearray()
    maps={};roles={};details={}
    for actor,result in results.items():
        scene=result['scene'];offset=len(data);data.extend(scene['model_data']);mapping={}
        suffix=struct.pack('<I',actor+1)
        for chunk in scene['chunks']:
            chunks.append(dict(chunk,index=len(chunks),offset=chunk['offset']+offset,end=chunk['end']+offset))
        for block in scene['blocks']:
            index=len(blocks);mapping[block['index']]=index
            b=dict(block,index=index,render_key=block['render_key']+suffix,component=f'P{actor+1} '+block['component'])
            for field in ('sig_offset','header_offset','vertex_offset','end_offset','chunk_limit'):
                if field in b:b[field]+=offset
            blocks.append(b);geometry[index]=scene['geometry_cache'][block['index']]
            source_roles,source_details,_=scene['prepared_part_names']
            roles[index]=source_roles.get(block['index'],block['component'])
            if block['index'] in source_details:details[index]=source_details[block['index']]
        maps[actor]=mapping
        for name,picture,ps2,meta in scene['automatic_result'][0]:
            pictures.append((f'P{actor+1} {name}',picture,ps2,dict(meta,
                assembly_keys=tuple(key+suffix for key in meta['assembly_keys']),component=f'P{actor+1} '+meta['component'])))
    scene=dict(primary['scene'],model_data=bytes(data),blocks=blocks,chunks=chunks,geometry_cache=geometry,
               prepared_part_names=(roles,details,'Move participants'),automatic_result=(pictures,'Move participants',len(blocks),1))
    return dict(primary,scene=scene),maps


class MoveSequence:
    def __init__(self,items,motions,results,*,cancelled=None,assembly=None,mirror_bounds=False):
        self.cancelled=cancelled
        self.items=items;self.motions=motions;self.phases=phases(items,motions)
        if not self.phases:raise ValueError('This move has no wrestler animation.')
        self.actors=tuple(sorted({a for p in self.phases for a in p.clips}))
        self.last_frame=self.phases[-1].end
        self.result,self.maps=assembly or assemble_actors(results)
        self.poses={}
        for i,c in enumerate(items):
            self.check_cancelled()
            if not c.auxiliary:self.poses[i]=MovePose(results[c.actor or 0]['scene'],motions[i],c.legacy)
        # A single floor/camera reference is retained throughout the move.
        self.origins=[];self.yaws=[]
        initial={a:next(c.initial for c in items if (c.actor or 0)==a and not c.auxiliary) for a in self.actors}
        positions={a:np.array(initial[a][:3]) for a in self.actors};yaws={a:initial[a][3] for a in self.actors};previous={}
        for phase in self.phases:
            origins={a:positions[a].copy() for a in self.actors};angles=dict(yaws)
            for actor,index in phase.clips.items():
                if actor in previous:
                    old,origin,yaw=previous[actor]
                    clip=items[old]
                    # II 1147D8 / Red 1D6BA4: commit the outgoing root
                    # displacement and facing only when its native flags say so.
                    # Some consecutive clips already use a shared local origin.
                    if clip.legacy:
                        flags=struct.unpack_from('<H',clip.metadata,14)[0]
                        translate=not flags&0x2000;turn=translate and not flags&0x20
                    else:
                        flags=clip.metadata[4];translate=bool(flags&0x10);turn=bool(flags&0x20)
                    if translate:
                        travel=motions[old].at(motions[old].last_frame)*np.array((1,-1,-1))
                        travel[1]=0;origins[actor]=origin+travel@(AXES@rotation((0,yaw,0))@AXES).T
                    if turn:
                        # Body joint 2 owns the facing rotation (track 1).
                        facing=self.poses[old].tracks[1].at(motions[old].last_frame)[1]
                        angles[actor]=yaw+(np.pi if clip.legacy and flags&0x10 and facing else facing)
            # II EE 251C70: metadata +5 assigns initial relative positions.
            # Shared-origin receiver clips (2/4) already contain the throw's
            # displacement; do not invent spacing based on category names.
            for actor,index in sorted(phase.clips.items(),key=lambda item:item[0]==1):
                clip=items[index]
                if clip.legacy or not clip.metadata:continue
                code=clip.metadata[5];other=0 if actor==1 else 1
                if other not in origins:continue
                if code in (2,4):origins[actor]=origins[other].copy();angles[actor]=angles[other]
                # 253A70/253C18 and 253DC0/253F58: front/back double teams.
                elif code in (3,5,6,7,9,11,13,14,16,17,18,19,29,54):
                    delta={13:np.pi/4,14:-np.pi/4,16:np.pi/4,17:-np.pi/4,19:-1.7324880361557007}.get(code,0.)
                    yaw=angles[other]+delta;distance=25. if code==11 else 6.963475704193115 if code==19 else 7.
                    direction=1 if code in (5,6,7,9,16,17) else -1
                    native=direction*distance*np.array((np.sin(yaw),0.,np.cos(yaw)))
                    origins[actor]=origins[other]+native*np.array((1,-1,-1))
                    angles[actor]=yaw+({6:np.pi/2,7:np.pi,19:2.517886161804199}.get(code,np.pi if code in (3,11,13,14,18,19,54) else 0.))
            for actor,index in phase.clips.items():previous[actor]=(index,origins[actor],angles[actor])
            self.origins.append(origins);self.yaws.append(angles);positions=origins;yaws=angles
        self.center,self.radius=self.bounds(both_orientations=mirror_bounds)

    def check_cancelled(self):
        if self.cancelled is not None and self.cancelled.is_set():
            from concurrent.futures import CancelledError
            raise CancelledError()

    def phase_at(self,frame):
        return next((n for n,p in enumerate(self.phases) if frame<p.end),len(self.phases)-1)

    def active(self,frame):
        n=self.phase_at(frame);active={}
        for actor in self.actors:
            found=next(((p.clips[actor],min(self.motions[p.clips[actor]].last_frame,max(0,frame-p.start)),j)
                        for j,p in reversed(list(enumerate(self.phases[:n+1]))) if actor in p.clips),None)
            if found is None:
                j=next(j for j,p in enumerate(self.phases) if actor in p.clips)
                found=(self.phases[j].clips[actor],0.,j)
            active[actor]=found
        return active

    def at(self,frame,*,mirror=False):
        output={}
        for actor,(index,local,phase) in self.active(frame).items():
            origin=self.origins[phase][actor];yaw=self.yaws[phase][actor]
            if mirror:origin=origin*np.array((-1.,1.,1.));yaw=-yaw
            r=AXES@rotation((0,yaw,0))@AXES
            geometry=self.poses[index].at(local,world=r,origin=origin,mirror=mirror)
            output.update((self.maps[actor][old],g) for old,g in geometry.items())
        return output

    def bounds(self,*,both_orientations=False):
        # Fit sampled full poses once; do not recenter/zoom every playback tick.
        bounds=[]
        for p in self.phases:
            samples=set(np.linspace(p.start,p.end,5))
            for index in p.clips.values():
                motion=self.motions[index]
                for i in (*motion.values.argmin(axis=0),*motion.values.argmax(axis=0)):
                    samples.add(p.start+float(motion.frames[i]))
            for f in sorted(samples):
                for mirror in ((False,True) if both_orientations else (False,)):
                    self.check_cancelled()
                    for g in self.at(float(f),mirror=mirror).values():
                        bounds.extend((g['vertices'].min(0),g['vertices'].max(0)))
        low,high=np.min(bounds,axis=0),np.max(bounds,axis=0)
        self.extents=(high-low)/2
        return tuple((low+high)/2),max(.001,float(np.linalg.norm(high-low)/2))
