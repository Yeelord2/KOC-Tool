"""Native move-to-animation lookups used by transfer validation.

II EE 118F50/118F90/118FC8 select the 60-byte definition and its motion IDs.
118D38/118E14/118E54 load uncached motions from MVS index (ID + 208A).
Legacy runtime moves are executable programs, not II-style definitions.
"""
import hashlib
import struct
from dataclasses import dataclass
from koctool.model.wrestler_audio import read_archive_entries
from koctool.codecs.motion import parse_motion,rotation_tracks


@dataclass(frozen=True)
class MoveDefinition:
    data:bytes
    flags:int
    animations:tuple


class ModernMoves:
    def __init__(self,source):
        self.source=source;self.data=source.assets.text.read(2007)
        self.metadata=source.assets.text.read(2008);self.clips={};self.identities={}
        if len(self.data)<16 or len(self.metadata)<16:
            raise ValueError('The native move or animation directory is truncated.')
        self.groups,self.count,self.definitions,self.references=struct.unpack_from('<4I',self.data)
        self.refs=16+4*self.groups;self.defs=self.refs+8*self.count
        self.motions=self.defs+60*self.definitions
        self.motion_count=struct.unpack_from('<I',self.metadata)[0]
        if self.motions+2*self.references!=len(self.data) or len(self.metadata)!=16+16*self.motion_count:
            raise ValueError('The native move or animation directory is truncated.')
        # EE 118F64/118FA4 load the family's first row using signed LH.
        # EE 118F74/118FB4 do the same for definition/motion-list indices.
        # Accepting unsigned high-bit indices would validate a Python lookup
        # that the game interprets as a pointer before its native table.
        for count,first in struct.iter_unpack('<2h',self.data[16:self.refs]):
            if count<0 or first<0 or first+count>self.count:
                raise ValueError('A move family exceeds its native signed-index table.')
        for _,count,flags,definition,start in struct.iter_unpack('<HbBhh',self.data[self.refs:self.defs]):
            if count<0 or definition<0 or definition>=self.definitions or start<0 or start+count>self.references:
                raise ValueError('Move dependencies exceed the native signed-index tables.')
        if any(i>=self.motion_count for (i,) in struct.iter_unpack('<H',self.data[self.motions:])):
            raise ValueError('A move references an absent animation.')

    def move(self,group,identity):
        if not 0<=group<self.groups:raise ValueError('Unknown native move family.')
        count,first=struct.unpack_from('<2h',self.data,16+group*4)
        if not 0<=identity<count or first+count>self.count:raise ValueError('Move ID exceeds its native family.')
        _,n,flags,definition,start=struct.unpack_from('<HbBhh',self.data,self.refs+8*(first+identity))
        if n<0 or not 0<=definition<self.definitions or start<0 or start+n>self.references:
            raise ValueError('Move dependencies exceed the native tables.')
        clips=struct.unpack_from('<'+str(n)+'H',self.data,self.motions+2*start)
        if any(i>=self.motion_count for i in clips):raise ValueError('A move references an absent animation.')
        return MoveDefinition(self.data[self.defs+60*definition:self.defs+60*(definition+1)],flags,clips)

    def load(self,identities):
        missing=sorted(set(identities)-self.clips.keys())
        if not missing:return
        if any(not 0<=i<self.motion_count for i in missing):raise ValueError('Invalid animation ID.')
        src=self.source
        payloads=read_archive_entries(src.path,'KC2FIRE.MVS',tuple(0x208A+i for i in missing),src.edits,src.files)
        for i,raw in zip(missing,payloads):
            motion=parse_motion(raw);tracks=rotation_tracks(motion)
            if len(motion.decoded)>0x10000:raise ValueError("An animation exceeds the native 64 KB decoding buffer.")
            # Metadata starts with a runtime pointer. The remaining twelve
            # bytes affect playback and therefore participate in matching.
            meta=self.metadata[20+16*i:32+16*i]
            self.clips[i]=(hashlib.sha256(meta+motion.decoded).digest(),len(tracks),motion.last_frame)

    def signature(self,group,identity):
        key=(group,identity)
        if key not in self.identities:
            move=self.move(*key);self.load(move.animations)
            self.identities[key]=(move.data,move.flags,tuple(self.clips[i][0] for i in move.animations))
        return self.identities[key]

    def equivalent(self,group,incoming,preferred,allowed):
        """Find an existing move by definition and clips, within its native family.

        Only IDs selectable in the destination menu are eligible. Matching
        names alone cannot establish equivalence between modified projects.
        """
        count,_=struct.unpack_from('<2h',self.data,16+group*4)
        choices=sorted({i for i in allowed if 0<=i<count},key=lambda i:(i!=preferred,i))
        for identity in choices:
            move=self.move(group,identity)
            if (move.data,move.flags)!=(incoming[0],incoming[1]):continue
            if self.signature(group,identity)==incoming:return identity
        return None
