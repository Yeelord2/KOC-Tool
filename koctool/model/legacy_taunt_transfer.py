"""Compile single-actor II taunts into the legacy native animation-queue form."""
import struct
from koctool.codecs.motion import convert_motion,parse_motion
from koctool.codecs.motion_bundle import split,append
from koctool.model.move_animation_data import ModernMoves
from koctool.model.wrestler_audio import read_archive_entries
from koctool.model.legacy_move_program import inspect
from koctool.model.legacy_move_pool import Pool
from koctool.model.wrestler_legacy_moves import script_tables
from koctool.model.wrestler_import import stage_text
from koctool.model.wrestler_additions import defaults
from koctool.model.modern_move_transfer import name_record


def add_taunt(source,target,identity,proposal,cancelled):
    a=target.assets;green=a.profile=='SLPM_652.06'
    if a.profile not in ('SLPM_651.76','SLPM_652.06'):raise ValueError('Expected a legacy destination.')
    modern=ModernMoves(source);move=modern.move(46,identity)
    if move.data[2:4]!=b'\x25\0' or move.flags or len(move.animations)!=1:
        raise ValueError('This taunt needs a different native execution form.')
    motion_id=move.animations[0]
    if modern.metadata[20+16*motion_id:32+16*motion_id]!=bytes.fromhex('30000501000000010a000000'):
        raise ValueError('This taunt uses nonstandard actor or playback metadata.')
    raw=read_archive_entries(source.path,'KC2FIRE.MVS',(0x208a+motion_id,),source.edits,source.files)[0]
    converted,_=convert_motion(raw,source_legacy=False,target_legacy=True,target_capacity=65536)
    if cancelled.is_set():raise InterruptedError('Import cancelled.')
    template=inspect(a,7,0,1)
    if len(template.instructions)!=2:raise ValueError('The native taunt template was changed.')
    first,last=template.instructions
    if (first.opcode,first.flags,last.opcode,last.flags)!=(1,0,1,8) or first.data[4:]!=bytes.fromhex('12003f000704080008000092'):
        raise ValueError('The native taunt queue parameters were changed.')
    number=10 if green else 9;bank_number=(1479 if green else 1099)+7
    catalog=a.text.read(number);base_catalog=defaults(a.text,number)
    if catalog[:16]!=struct.pack('<I',len(catalog)-16)+bytes(12) or (len(catalog)-16)%64:
        raise ValueError('Unrecognized native move-name directory.')
    _,encoded=name_record(source.assets.text.read(2009),45,identity)
    if len(encoded)>52:raise ValueError('The move name exceeds the legacy 51-byte field.')
    template_rows=[catalog[p:p+64] for p in range(16,len(catalog),64)
                   if struct.unpack_from('<3h',catalog,p+52)==(7,0,1)]
    if len(template_rows)!=1:raise ValueError('The native taunt catalogue template is ambiguous.')
    record=bytearray(template_rows[0])
    pool=Pool(a.executable,a.profile)
    native_table=script_tables()['green' if green else 'red']['7:0']
    known=[struct.unpack_from('<h',catalog,p+56)[0] for p in range(16,len(catalog),64)
           if struct.unpack_from('<2h',catalog,p+52)==(7,0)]
    table=pool.table(native_table,max(known)+1);new_id=table['count']
    if new_id>255:raise ValueError('The legacy taunt family has no remaining move IDs.')
    bank=a.text.read(bank_number);clips=split(bank);decoded=parse_motion(converted,legacy=True).decoded
    clip_id=next((i for i,c in enumerate(clips) if parse_motion(c,legacy=True).decoded==decoded),len(clips))
    new_bank=append(bank,(converted,),capacity=65536) if clip_id==len(clips) else bank
    # +2 is a native response/cue selector, not a catalogue row ID. Preserve
    # the verified destination response; never feed an appended name index
    # into it. +12 is the starting animation frame (Red 1D6EFC/1D7030).
    param=bytearray(first.data);struct.pack_into('<H',param,0,clip_id)
    struct.pack_into('<h',param,12,0)
    parameter=pool.allocate(param)
    program=pool.allocate(struct.pack('<4BI',first.opcode,first.flags,first.jump,first.actor_state,parameter)+
                          struct.pack('<4BI',last.opcode,last.flags,last.jump,last.actor_state,last.payload))
    if pool.append(table,program)!=new_id:raise ValueError('Move table allocation changed during compilation.')
    pool.info['moves'].append({'kind':7,'group':0,'identity':new_id,'program':program,'bank':7,'clip':clip_id})
    exe=pool.finish()
    record[:52]=encoded.ljust(52,b'\0');struct.pack_into('<h',record,56,new_id)
    def names(data):
        if len(data)!=len(catalog):raise ValueError('Move creation defaults have a different catalogue size.')
        result=bytearray(data+record);struct.pack_into('<I',result,0,len(result)-16);return bytes(result)
    files={number:names(catalog)};bases={number:names(base_catalog)}
    if new_bank!=bank:
        base_bank=defaults(a.text,bank_number)
        if len(split(base_bank))!=len(clips):raise ValueError('Animation creation defaults have a different clip count.')
        files[bank_number]=new_bank;bases[bank_number]=append(base_bank,(converted,),capacity=65536)
    # Everything is prepared before changing the private destination snapshot.
    from types import SimpleNamespace
    verified=inspect(SimpleNamespace(profile=a.profile,executable=exe),7,0,new_id)
    if verified.instructions[0].data!=bytes(param) or verified.instructions[1]!=last:
        # Addresses differ for the copied instruction, but its complete operands must agree.
        v=verified.instructions[1]
        if verified.instructions[0].data!=bytes(param) or (v.opcode,v.flags,v.jump,v.actor_state,v.payload,v.data)!=(last.opcode,last.flags,last.jump,last.actor_state,last.payload,last.data):
            raise ValueError('Compiled taunt failed native program verification.')
    stage_text(a,files,bases);a.executable=exe;a.palette_engine.exe=exe
    name=encoded.rstrip(b'\0').decode('cp932')
    proposal.add('Animation',motion_id,name,'Reuse' if clip_id<len(clips) else 'Add',clip_id,
        'Preserve the complete source skeletal animation and supported timed events in legacy bank 0007; use the 64 KB native playback buffers.')
    proposal.add('Moves',identity,name,'Add',new_id,
        'Append the taunt catalogue entry and a native two-instruction playback/reset program; existing moves and clips stay in place.')
    proposal.add('Taunt response',identity,name,'Adapt',new_id,
        'Use the native one-hand-raised taunt response/cue selector and return-to-stance behavior. Play the complete source animation from frame 0, retaining its length and supported timed events; II-only taunt response settings use the destination template.')
    return new_id
