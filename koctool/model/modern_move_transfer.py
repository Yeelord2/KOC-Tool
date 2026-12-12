"""Add complete II move records and their animation assets to a private import.

Move tables use signed 16-bit family/definition/list offsets (118F50..119024).
The edit and runtime name pools are separate (1190A0, 1191C8, 119320).
Existing family-local move IDs, string offsets and animation IDs are retained.
118970 loads the move table with a null destination; 28B178 obtains the
archive allocation length through 28B0B8/28AFF8 before allocating at 289590.
The table can grow independently of the fixed per-animation decoding buffer.
This module deliberately requires II on both sides; legacy scripts are not II records.
"""
import struct
from koctool.model.move_animation_data import ModernMoves
from koctool.model.wrestler_import import stage_text
from koctool.model.wrestler_additions import defaults
from koctool.model.wrestler_audio import read_archive_entries
from koctool.codecs.motion import parse_motion


def name_tables(data,width):
    if len(data)<16 or width not in (4,12):raise ValueError('The move-name header is truncated or unsupported.')
    groups,count,size=struct.unpack_from('<3I',data)
    start=16+groups*8;pool=start+count*width
    if pool+size!=len(data):raise ValueError('The move-name directory is truncated.')
    return groups,count,start,pool


def name_record(data,group,identity,*,runtime=False,count=None):
    width=4 if runtime else 12;groups,total,start,pool=name_tables(data,width)
    if not 0<=group<groups:raise ValueError('The move has no destination name family.')
    _,n,first=struct.unpack_from('<HHI',data,16+group*8)
    n=count if runtime else n
    if n is None or first+n>total:raise ValueError('The move-name family exceeds its directory.')
    if runtime:
        if not 0<=identity<n:raise ValueError('Missing runtime move name.')
        index=first+identity
    else:
        matches=[first+i for i in range(n) if struct.unpack_from('<H',data,start+(first+i)*12+4)[0]==identity]
        if len(matches)!=1:raise ValueError('The source move name is missing or ambiguous.')
        index=matches[0]
    row=data[start+index*width:start+(index+1)*width]
    offset=struct.unpack_from('<I',row)[0]
    if offset>=len(data)-pool:raise ValueError('The move-name string is outside its pool.')
    end=data.index(b'\0',pool+offset)
    return row,data[pool+offset:end+1]


def append_name(data,group,old_count,row,name,identity,*,runtime=False):
    width=4 if runtime else 12;groups,total,start,pool=name_tables(data,width)
    if not 0<=group<groups:raise ValueError('The destination move-name family is absent.')
    _,n,first=struct.unpack_from('<HHI',data,16+group*8)
    n=old_count if runtime else n
    if first+n>total or total+n>=65536 or n>=65535:raise ValueError('The native move-name table is full.')
    directory=bytearray(data[:start]);records=data[start:pool];strings=data[pool:]
    new=bytearray(row);struct.pack_into('<I',new,0,len(strings))
    if not runtime:struct.pack_into('<H',new,4,identity)
    # Consecutive additions to the current tail family need only one new row.
    tail=first+n==total;extra=new if tail else records[first*width:(first+n)*width]+new
    next_first=first if tail else total;new_total=total+1 if tail else total+n+1
    struct.pack_into('<I',directory,4,new_total)
    struct.pack_into('<I',directory,8,len(strings)+len(name))
    # Runtime +2 is an attribute, not a count. Native getters use +4 as LHU.
    if not runtime:struct.pack_into('<H',directory,16+group*8+2,n+1)
    struct.pack_into('<I',directory,16+group*8+4,next_first)
    return bytes(directory)+records+extra+strings+name,new_total-1


def append_definition(data,group,definition,flags,animations,name_id):
    groups,total,definitions,references=struct.unpack_from('<4I',data)
    refs=16+4*groups;defs=refs+8*total;motions=defs+60*definitions
    if motions+2*references!=len(data) or len(definition)!=60:raise ValueError('The native move table is truncated.')
    if not 0<group<groups:raise ValueError('Only an existing selectable move family can be extended.')
    count,first=struct.unpack_from('<2h',data,16+4*group)
    if count>=1024 or total+count>=32768 or definitions>=32768 or references+len(animations)>32767:
        raise ValueError('The move exceeds the native family or signed-index limit.')
    if len(animations)>127:raise ValueError('The move has too many animation references.')
    directory=bytearray(data[:refs]);old_refs=data[refs:defs]
    new=struct.pack('<HbBhh',name_id,len(animations),flags,definitions,references)
    tail=first+count==total;extra=new if tail else old_refs[first*8:(first+count)*8]+new
    struct.pack_into('<4I',directory,0,groups,total+1 if tail else total+count+1,definitions+1,references+len(animations))
    struct.pack_into('<2h',directory,16+4*group,count+1,first if tail else total)
    return bytes(directory)+old_refs+extra+data[defs:motions]+definition+data[motions:]+struct.pack('<'+'H'*len(animations),*animations),count


class ModernMoveTransfer:
    def __init__(self,source,target,proposal,cancelled,progress):
        if source.assets.profile!=target.assets.profile or source.assets.profile!='SLPM_656.02':
            raise ValueError('Complete native move addition currently requires two KOC II projects.')
        self.source=source;self.target=target;self.proposal=proposal;self.cancelled=cancelled;self.progress=progress
        self.sm=ModernMoves(source);self.tm=ModernMoves(target);self.mapped={};self.animation_map={};self.animation_index=None;self.added={}

    def check(self):
        if self.cancelled.is_set():raise InterruptedError('Import cancelled.')

    def animation(self,identity):
        if identity in self.animation_map:return self.animation_map[identity]
        self.check();self.sm.load((identity,));signature=self.sm.clips[identity][0]
        if identity<self.tm.motion_count:
            self.tm.load((identity,))
            if self.tm.clips[identity][0]==signature:
                self.animation_map[identity]=identity;return identity
        if self.animation_index is None:
            self.progress('Comparing destination animations before adding missing clips...')
            self.tm.load(range(self.tm.motion_count));self.check()
            self.animation_index={}
            for i,info in self.tm.clips.items():self.animation_index.setdefault(info[0],i)
        value=self.animation_index.get(signature)
        if value is None:
            from koctool.model.motion_additions import prepare_add
            raw=read_archive_entries(self.source.path,'KC2FIRE.MVS',(0x208A+identity,),self.source.edits,self.source.files)[0]
            metadata=self.sm.metadata[16+16*identity:32+16*identity]
            updates,value=prepare_add(self.target,raw,metadata)
            for path,edit,plan in updates:
                self.target.edits[path]=edit;self.target.files[path]=plan
                if path==self.target.assets.text.iso_key:self.target.assets.text.install(edit.replacements)
            old_clips=self.tm.clips;self.tm=ModernMoves(self.target);self.tm.clips.update(old_clips)
            self.tm.clips[value]=self.sm.clips[identity];self.animation_index[signature]=value
            self.proposal.add('Animations',identity,f'Animation {identity:04X}','Add',value,
                f'Append the complete native clip and playback metadata ({len(parse_motion(raw).decoded):,} decoded bytes / 65,536). Existing animation IDs are retained.')
        else:self.proposal.add('Animations',identity,f'Animation {identity:04X}','Reuse',value,'Decoded motion and native playback metadata match.')
        self.animation_map[identity]=value;return value

    def map(self,group,identity,allowed,name,*,clutch=False):
        key=(group,identity)
        if key in self.mapped:return self.mapped[key]
        self.check();signature=self.sm.signature(group,identity)
        value=self.tm.equivalent(group,signature,identity,set(allowed)|self.added.get(group,set()))
        if value is not None:
            if clutch and value!=identity:raise ValueError('This clutch has a different native ID; dependent families and transitions need remapping.')
            self.mapped[key]=value;return value
        if clutch:raise ValueError('Adding a parent clutch requires new dependent families and native transition routing.')
        if (group,identity) in ((1,106),(59,9),(75,25),(75,26)):
            raise ValueError('This move has additional hard-coded native routing tied to its original ID; that routing cannot be silently reassigned.')
        # The whole definition and ordered actor/phase clip list are retained.
        # A different executable may redefine hard-coded behavior referenced by them.
        if self.source.assets.executable!=self.target.assets.executable:
            from koctool.model.edit_text_catalogue import executable_offset
            for address,size in ((0x112938,0x780),(0x118F50,0xD8)):
                s=executable_offset(self.source.assets.executable,address,size);t=executable_offset(self.target.assets.executable,address,size)
                if self.source.assets.executable[s:s+size]!=self.target.assets.executable[t:t+size]:
                    raise ValueError('The projects use different native move execution code.')
        move=self.sm.move(group,identity);count,_=struct.unpack_from('<2h',self.tm.data,16+4*group)
        source_count,_=struct.unpack_from('<2h',self.sm.data,16+4*group)
        edit_row,edit_name=name_record(self.source.assets.text.read(2009),group-1,identity)
        run_row,run_name=name_record(self.source.assets.text.read(2012),group,identity,runtime=True,count=source_count)
        animations=tuple(self.animation(i) for i in move.animations)
        a=self.target.assets;files={};bases={}
        for baseline,output in ((False,files),(True,bases)):
            read=lambda n:defaults(a.text,n) if baseline else a.text.read(n)
            old_count,_=struct.unpack_from('<2h',read(2007),16+4*group)
            if old_count!=count:raise ValueError('Move creation defaults have a different family count.')
            output[2009],_=append_name(read(2009),group-1,count,edit_row,edit_name,count)
            output[2012],name_id=append_name(read(2012),group,count,run_row,run_name,count,runtime=True)
            output[2007],new_id=append_definition(read(2007),group,move.data,move.flags,animations,name_id)
            if new_id!=count:raise ValueError('Move creation defaults have mismatched IDs.')
        stage_text(a,files,bases)
        old_clips=self.tm.clips;self.tm=ModernMoves(self.target);self.tm.clips.update(old_clips)
        if self.tm.signature(group,count)!=signature:raise ValueError('Added move failed complete dependency verification.')
        self.mapped[key]=count;self.added.setdefault(group,set()).add(count)
        self.proposal.add('Moves',identity,name,'Add',count,
            f'Append native family {group:04X} move, both name catalogues, the complete 60-byte definition and {len(animations)} ordered animation references. Existing moves remain unchanged.')
        return count
