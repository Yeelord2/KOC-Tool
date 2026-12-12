"""Grow native rosters without consuming any created-wrestler slots.

KOC2 descriptor IDs stay stable. Only the descriptor block grows; packed records
are appended and retain their indices. The mode-copy limit is deliberately
kept at the original regular roster boundary (EE 1B41B0).
"""
import copy
import struct
from dataclasses import replace
from koctool.model.wrestler_records import MODERN, II_BANKS, WrestlerRecords
from koctool.archive.archive_injection import prepare_replacement, build_archive, creation_replacement
from koctool.archive.file_types import decoded_entry

SIZE=0x8ED
SYNC_OFFSET=0x1B41B0-0xFF000
SYNC_ORIGINAL=0x0C045702
SYNC_EXPANDED=0x2402009B  # addiu v0,zero,155; preserves the following delay-slot NOP


def split(data):
    if len(data)<16:raise ValueError('Truncated wrestler database.')
    count,total=struct.unpack_from('<2I',data)
    start=16+count*64
    if not 0<count<32768 or not 0<total<=65535 or start+total*SIZE!=len(data):
        raise ValueError('Invalid wrestler database layout.')
    descriptors=[data[16+i*64:80+i*64] for i in range(count)]
    records=[data[start+i*SIZE:start+(i+1)*SIZE] for i in range(total)]
    for i,d in enumerate(descriptors):
        n=d[10]
        if struct.unpack_from('<H',d)[0]!=i or not 1<=n<=4:
            raise ValueError('Unsupported wrestler descriptor identity or attire count.')
        if any(struct.unpack_from('<H',d,2+k*2)[0]>=total for k in range(n)):
            raise ValueError('An attire points outside the wrestler database.')
    return descriptors,records


def join(header,descriptors,records):
    if len(descriptors)>=32768 or len(records)>65535:
        raise ValueError('The native wrestler or attire ID limit has been reached.')
    result=struct.pack('<2I',len(descriptors),len(records))+header[8:16]+b''.join(descriptors)+b''.join(records)
    split(result)
    return result


def is_created_slot(descriptor, records):
    """Identify a game-managed edit slot in a disc roster by its packed record.

    Promotion IDs can move, and descriptor availability can be edited. The
    first attire keeps the edit-slot marker; copying to the normal roster
    clears this byte.
    """
    first = struct.unpack_from('<H', descriptor, 2)[0]
    return records[first][3] in (1, 3, 5)


def default_files(text):
    from koctool.model.edit_presets import SPECS
    numbers=II_BANKS if text.profile==MODERN else tuple(n+i for n in SPECS[text.profile] for i in (0,1))
    return {n-1:creation_replacement(r) for n in numbers
            if (r:=text.replacements.get(n-1)) is not None and r.creation}


def defaults(text,number):
    document=getattr(text,'original_document',text.document)
    previous=text.replacements.get(number-1)
    creation=previous.creation if previous and previous.creation else None
    cache=getattr(text,'_wrestler_default_cache',{})
    old=cache.get(number)
    if old and old[0] is document and old[1] is creation:return old[2]
    data=creation_replacement(previous).asset_data if creation else decoded_entry(document,number-1)
    cache[number]=(document,creation,data);text._wrestler_default_cache=cache
    return data


def copy_to_roster(data,descriptor,source_records,promotion):
    ds,rs=split(data);identity=len(ds)
    d=bytearray(descriptor)
    d[:10]=bytes(10);struct.pack_into('<H',d,0,identity)
    d[10]=d[14]=len(source_records);d[11]=promotion;d[16]=0
    order=max((struct.unpack_from('<H',x,12)[0] for x in ds if x[11]==promotion),default=-1)+1
    if order>32767:raise ValueError('This promotion has no remaining native member positions.')
    struct.pack_into('<H',d,12,order)
    for slot,source in enumerate(source_records):
        struct.pack_into('<H',d,2+slot*2,len(rs))
        r=bytearray(source);struct.pack_into('<H',r,0,identity)
        r[2]=(r[2]&0xFC)|slot;r[3]=0
        rs.append(bytes(r))
    ds.append(bytes(d))
    return join(data,ds,rs),identity


def add_attire(data,identity,record):
    ds,rs=split(data)
    if not 0<=identity<len(ds):raise ValueError('Select an existing wrestler.')
    d=bytearray(ds[identity]);slot=d[10]
    if slot>=4:raise ValueError('This wrestler already has all four attire slots.')
    if is_created_slot(d, rs):raise ValueError('Created-wrestler slots are reserved for the game.')
    r=bytearray(record);struct.pack_into('<H',r,0,identity)
    r[2]=(r[2]&0xFC)|slot;r[3]=0
    struct.pack_into('<H',d,2+slot*2,len(rs));d[10]=d[14]=slot+1
    rs.append(bytes(r));ds[identity]=bytes(d)
    return join(data,ds,rs),slot+1


def prepare(assets,source_file,identity,costume,*,operation,promotion=None,first=None,last=None):
    if assets.profile!=MODERN:
        from koctool.model.legacy_wrestler_additions import prepare_files
        files,baselines,target=prepare_files(assets,source_file,identity,operation=operation,promotion=promotion,first=first,last=last)
        # Green's Red-link save routine assumed 154 normal wrestlers; make it
        # read the live count so the new wrestler is included (no-op on Red).
        from koctool.model.legacy_created_capacity import patch_link
        return finish(assets,files,baselines,patch_link(assets.executable,assets.profile),target)
    if source_file not in II_BANKS:raise ValueError('Unknown wrestler database.')
    text=assets.text;records=WrestlerRecords(assets)
    source=next((r for r in records.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==(source_file,identity,costume)),None)
    if source is None:raise ValueError('Select a named wrestler and an existing attire.')
    ds,rs=split(text.read(source_file));d=ds[identity]
    files={};baselines={};exe=assets.executable
    if operation in ('copy','create'):
        from koctool.model.stable_records import StableRecords,StableBank
        choices=StableRecords(text).stables(StableBank(2000,2001,''))
        if promotion is None or not any(s.id==promotion and not s.reserved and s.name and s.availability in (0,1) for s in choices):
            raise ValueError('Choose an available normal-roster promotion.')
        # Copy effective data, including the native regular-to-mode sharing.
        payloads=[]
        for slot in range(d[10]):
            peer=next(r for r in records.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==(source_file,identity,slot+1))
            payloads.append(records.data(peer)[peer.name_offset:peer.name_offset+SIZE])
        if operation=='create':
            from koctool.model.wrestler_records import encoded_name
            if not (first or '').strip() and not (last or '').strip():raise ValueError('Enter a name for the new wrestler.')
            first_bytes=encoded_name(first or '',15);last_bytes=encoded_name(last or '',21)
            named=[]
            for payload in payloads:
                payload=bytearray(payload);payload[4:19]=first_bytes;payload[19:40]=last_bytes
                payload[40:73]=bytes(33)  # Do not inherit the starter's nickname.
                payload[0x7A]&=0xF8  # First field then second, separated by a space.
                named.append(bytes(payload))
            payloads=named
        files[2000],new_id=copy_to_roster(text.read(2000),d,payloads,promotion)
        baselines[2000],default_id=copy_to_roster(defaults(text,2000),d,payloads,promotion)
        if new_id!=default_id:raise ValueError('The roster creation baseline has a different ID count.')
        word,delay=struct.unpack_from('<2I',exe,SYNC_OFFSET)
        if word not in (SYNC_ORIGINAL,SYNC_EXPANDED) or delay!=0:
            raise ValueError('Unsupported game-mode roster synchronization code.')
        out=bytearray(exe);struct.pack_into('<I',out,SYNC_OFFSET,SYNC_EXPANDED);exe=bytes(out)
        target=(2000,new_id,1)
    elif operation=='attire':
        if source_file!=2000:raise ValueError('Add attires to a normal-roster wrestler. Copy a sample to the normal roster first.')
        payload=records.data(source)[source.name_offset:source.name_offset+SIZE]
        files[2000],new_slot=add_attire(text.read(2000),identity,payload)
        baselines[2000],default_slot=add_attire(defaults(text,2000),identity,payload)
        if new_slot!=default_slot:raise ValueError('The attire creation baseline has a different slot count.')
        # Active modes synchronize stock regular IDs by costume index. Extend
        # their descriptor only when that costume does not exist already.
        if identity<155:
            for number in (2019,2020):
                current=text.read(number);base=defaults(text,number)
                mds,mrs=split(current)
                while mds[identity][10]<new_slot:
                    slot=mds[identity][10]
                    # Keep the mode profile; synchronize gameplay as the game does.
                    from koctool.model.wrestler_mode_data import SHARED_SPANS
                    mode_record=bytearray(mrs[struct.unpack_from('<H',mds[identity],2)[0]])
                    regular_ds,regular_rs=split(files[2000])
                    regular_record=regular_rs[struct.unpack_from('<H',regular_ds[identity],2+slot*2)[0]]
                    for start,end,mask in SHARED_SPANS:
                        for i in range(start,end):mode_record[i]=(mode_record[i]&~mask)|(regular_record[i]&mask)
                    current,_=add_attire(current,identity,mode_record)
                    base,_=add_attire(base,identity,mode_record)
                    mds,mrs=split(current)
                if current!=text.read(number):files[number]=current;baselines[number]=base
        target=(2000,identity,new_slot)
    else:raise ValueError('Unknown wrestler addition operation.')
    return finish(assets,files,baselines,exe,target)


def finish(assets,files,baselines,exe,target):
    text=assets.text;changes=dict(text.replacements)
    for number,data in files.items():
        baseline=baselines[number]
        changes[number-1]=replace(prepare_replacement(text.document,number-1,data,'Match original','Wrestler records',text.game),
            asset_data=data,creation=(baseline,len(baseline),0))
    plan=build_archive(text.document,changes,text.game)
    candidate=copy.copy(assets);candidate.text=copy.copy(text);candidate.text.install(changes);candidate.executable=exe
    fresh=WrestlerRecords(candidate)
    row=next(r for r in fresh.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==target)
    return changes,plan,exe,target
