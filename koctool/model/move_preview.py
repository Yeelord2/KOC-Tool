"""Read-only native move clips, respecting project replacements."""
from dataclasses import dataclass
from koctool.codecs.motion import parse_motion
from koctool.codecs.motion_bundle import split

@dataclass(frozen=True)
class Clip:
    label:str
    raw:bytes
    legacy:bool
    actor:int|None=None
    metadata:bytes=b''
    auxiliary:bool=False
    initial:tuple=(0.,0.,0.,0.)

    def motion(self):
        """Parsed once per clip; Motion objects are treated as immutable."""
        motion=self.__dict__.get('_motion')
        if motion is None:
            motion=parse_motion(self.raw,legacy=self.legacy)
            object.__setattr__(self,'_motion',motion)
        return motion

    def tracks(self):
        from koctool.codecs.motion import rotation_tracks
        return rotation_tracks(self.motion(),legacy=self.legacy)


def clips(source,details,index,value,values,*,selector=None):
    values={k:int(v) for k,v in values.items()}
    if details.modern:
        from koctool.model.move_animation_data import ModernMoves
        from koctool.model.wrestler_import_modern import group_for
        from koctool.model.wrestler_audio import read_archive_entries
        directory=ModernMoves(source)
        group,identity=selector if selector is not None else (group_for(details,values,index),value)
        # Native edit preview 112938 selects the successful move path, omitting
        # attack attempts whose hit branch has its own paired animation.
        if group==75 and identity in (25,26):group,identity=0,{25:0x1CD,26:0x1D1}[identity]
        move=directory.move(group,identity)
        skip=1 if move.data[3] in (0x1B,0x16) else 2 if move.data[3]==0x1C else 0
        ids=move.animations[skip:]
        if (group,identity)==(1,106):ids=ids[:1]
        if (group,identity)==(59,9):
            ids+=directory.move(0,0x216).animations[:2]+directory.move(0,0x245).animations[:2]
        data=read_archive_entries(source.path,'KC2FIRE.MVS',tuple(0x208A+i for i in ids),source.edits,source.files)
        result=[]
        for i,raw in zip(ids,data):
            meta=directory.metadata[16+16*i:32+16*i];actor=meta[4]&3
            # Native edit preview 112938 swaps attacker/receiver for reversals.
            if actor!=3 and (group==11 or 37<=group<=40):actor=int(actor==0)
            from koctool.codecs.motion import rotation_tracks
            # Actor selector 3 can also be P4. Distinguish prop skeletons by
            # their actual track layout rather than discarding every P4.
            auxiliary=actor==3 and len(rotation_tracks(parse_motion(raw)))!=53
            result.append(Clip(f'{"Accessory" if auxiliary else "P"+str(actor+1)} - Animation {i:04X}',
                               raw,False,actor,meta,auxiliary))
        return tuple(result),''
    from koctool.model.legacy_move_program import resolve,inspect,inspect_address
    selector=selector if selector is not None else resolve(details,index,value,values)
    program=inspect(source.assets,*selector,preview=True);banks={};result=[]
    unresolved=bool(program.unresolved)
    start=1479 if source.assets.profile=='SLPM_652.06' else 1099
    # Red 1D6558 stores opcode 35's program at actor +1E8 for successful
    # contact. Preview that branch, like II's native successful-hit selection.
    contact=next((i.payload for i in program.instructions if i.operation==35),None)
    if contact:
        target=inspect_address(source.assets,contact,preview=True)
        if any(i.operation==1 for i in target.instructions):program=target
    for instruction in program.instructions:
        if instruction.operation!=1:continue
        import struct
        bank=instruction.data[8];identity=struct.unpack_from('<H',instruction.data)[0]
        if bank not in banks:banks[bank]=split(source.assets.text.read(start+bank))
        if identity>=len(banks[bank]):raise ValueError('The animation ID exceeds its native bank.')
        if instruction.actor>2:raise ValueError('This animation uses an unverified actor selector.')
        actor=instruction.actor
        if selector[0]&0x3fff==31 and selector[0]&0xc000 and actor<2:actor=1-actor
        result.append(Clip(f'P{actor+1} - {bank:04X}:{identity:04X}',banks[bank][identity],True,actor,instruction.data,
                           initial=legacy_placement(selector,actor,contact=bool(contact))))
    warning='This move has conditional game instructions; the preview shows its first animation path. Hit, positioning, submission and escape conditions are not simulated.' if unresolved or program.unresolved else ''
    return tuple(result),warning


def legacy_placement(selector,actor,*,contact=False):
    """Native Edit preview setup: Red 1D7728, Green 1E5FD0.

    Actors share the move origin for authored clutch pairs. Other families
    place the receiver seven units ahead, or stage a three-person formation.
    Values below are the native floats, not spacing guessed from move names.
    """
    import math
    kind,group,identity=selector;kind&=0x3fff
    if kind==30:
        if group in (0,1):
            return ((-4.949999809265137,0.,4.949999809265137,3.926990509033203),
                    (0.,0.,0.,0. if group==0 else 3.141592502593994),
                    (4.949999809265137,0.,4.949999809265137,2.356194257736206))[actor]
        if group==2:
            return ((4.949999809265137,0.,4.949999809265137,2.356194257736206),
                    (0.,0.,0.,5.497786521911621),
                    (4.399999618530273,0.,-5.299999713897705,0.))[actor]
    if actor!=1:return (0.,0.,0.,0.)
    yaw=None
    if kind in (9,12,14,23) or kind in (8,11,13) and contact:yaw=math.pi
    elif kind==10 and group==0 and contact:yaw=0. if identity==24 else math.pi
    elif kind in (15,16,17):yaw=(0.,math.pi*1.5,math.pi)[min(group,2)]
    elif kind in (18,19,20,22):yaw=(math.pi,math.pi*1.5,0.)[min(group,2)]
    elif kind==21:yaw=0. if group==0 else math.pi
    elif kind==31 and group==3:yaw=math.pi
    return (0.,0.,7.,yaw) if yaw is not None else (0.,0.,0.,0.)


def name_selector(catalogue,ref):
    """Resolve the selected name by its native table address, never by its label."""
    import struct
    details=catalogue.details
    if catalogue.modern:
        data=catalogue.source.read(2009);count=struct.unpack_from('<I',data)[0]
        matches=[]
        for group in range(count):
            _,n,first=struct.unpack_from('<HHI',data,16+8*group)
            if first<=ref.index<first+n:
                identity=struct.unpack_from('<H',data,16+count*8+ref.index*12+4)[0]
                matches.append((group+1,identity))
        if len(matches)!=1:raise ValueError('This shared name has multiple native families. Preview it from a wrestler move slot.')
        return matches[0]
    record=(ref.index-16)//64
    _,kind,group,identity,_,_=details.move_catalog[record]
    kind=abs(kind)
    if kind>=32:raise ValueError('This move family has no verified animation selector yet.')
    if identity<0:
        data=details.assets.text.read(10 if catalogue.green else 9)
        reverse=struct.unpack_from('<b',data,16+record*64+58)[0]
        kind|=0x4000 if reverse==-1 else 0x8000
        identity=abs(identity) if reverse in (-1,0) else 0
    if kind&0x3fff==10 and group==2:group=0
    return kind,group,identity
