"""Delete added normal-roster records; retail records and CAW pools are protected."""
import copy
import struct
from dataclasses import replace
from koctool.archive.archive_injection import prepare_replacement,build_archive
from koctool.archive.file_types import decoded_entry
from koctool.model.wrestler_additions import split,join,defaults,is_created_slot


def regular_file(assets):
    if assets.profile=='SLPM_656.02':return 2000
    from koctool.model.edit_presets import SPECS
    return SPECS[assets.profile][0]


def original_count(assets):
    text=assets.text;number=regular_file(assets)
    document=getattr(text,'original_document',text.document)
    key=(id(document),number);cache=getattr(text,'_retail_roster_counts',{})
    if key in cache:return cache[key]
    raw=decoded_entry(document,(number if assets.profile=='SLPM_656.02' else number+1)-1)
    count=struct.unpack_from('<I',raw)[0] if assets.profile=='SLPM_656.02' else struct.unpack_from('<H',raw,28)[0]
    cache[key]=count;text._retail_roster_counts=cache;return count


def can_delete(assets,number,identity):
    if number!=regular_file(assets) or type(identity) is not int or identity<original_count(assets):return False
    if assets.profile=='SLPM_656.02':
        ds,rs=split(assets.text.read(number))
        return identity<len(ds) and not is_created_slot(ds[identity],rs)
    from koctool.model.legacy_wrestler_additions import split as legacy_split
    arrays=legacy_split(assets.text.read(number),assets.text.read(number+1))
    return identity<len(arrays[14])


def remove_modern(data,identity):
    ds,rs=split(data);deleted=ds[identity]
    if is_created_slot(deleted,rs):raise ValueError('Created-wrestler slots cannot be deleted.')
    referenced={struct.unpack_from('<H',d,2+k*2)[0] for i,d in enumerate(ds) if i!=identity for k in range(d[10])}
    removed={struct.unpack_from('<H',deleted,2+k*2)[0] for k in range(deleted[10])}-referenced
    record_map={old:new for new,old in enumerate(i for i in range(len(rs)) if i not in removed)}
    roster_map={old:new for new,old in enumerate(i for i in range(len(ds)) if i!=identity)}
    promotion=deleted[11];position=struct.unpack_from('<H',deleted,12)[0]
    out=[]
    for old,d in enumerate(ds):
        if old==identity:continue
        created=is_created_slot(d,rs)
        d=bytearray(d);struct.pack_into('<H',d,0,roster_map[old])
        for k in range(d[10]):struct.pack_into('<H',d,2+k*2,record_map[struct.unpack_from('<H',d,2+k*2)[0]])
        if not created and d[11]==promotion and struct.unpack_from('<H',d,12)[0]>position:
            struct.pack_into('<H',d,12,struct.unpack_from('<H',d,12)[0]-1)
        out.append(bytes(d))
    records=[]
    for old,r in enumerate(rs):
        if old in removed:continue
        owner=struct.unpack_from('<H',r)[0]
        if owner in roster_map:
            r=bytearray(r);struct.pack_into('<H',r,0,roster_map[owner]);r=bytes(r)
        records.append(r)
    return join(data,out,records)


def remove_legacy(data,header,identity):
    from koctool.model.legacy_wrestler_additions import split as legacy_split
    arrays=legacy_split(data,header);promotion=arrays[1][identity][0x34]
    position=struct.unpack_from('<H',arrays[13][identity])[0];count=len(arrays[14])
    for array in arrays:array.pop(identity)
    for i in range(identity,count-1):
        row=bytearray(arrays[14][i]);struct.pack_into('<I',row,0,i);arrays[14][i]=bytes(row)
    for i,row in enumerate(arrays[13]):
        order=struct.unpack_from('<H',row)[0]
        if arrays[1][i][0x34]==promotion and order>position:
            row=bytearray(row);struct.pack_into('<H',row,0,order-1);arrays[13][i]=bytes(row)
    h=bytearray(header);struct.pack_into('<15H',h,0,*(len(a) for a in arrays))
    result=b''.join(b''.join(a) for a in arrays);legacy_split(result,h)
    return result,bytes(h)


def last_added(assets,number):
    """Red/Green: the only added wrestler whose removal keeps other IDs stable."""
    from koctool.model.legacy_wrestler_additions import split as legacy_split
    return len(legacy_split(assets.text.read(number),assets.text.read(number+1))[14])-1


def original_descriptors(text,number):
    """KOC II: the disc's own wrestler descriptors of database ``number`` (before anything the project added)."""
    document=getattr(text,'original_document',text.document)
    key=(id(document),number);cache=getattr(text,'_retail_descriptors',{})
    if key not in cache:
        cache[key]=tuple(split(decoded_entry(document,number-1))[0]);text._retail_descriptors=cache
    return cache[key]


def original_attires(assets,number,identity):
    """How many attires wrestler ``identity`` has on the disc itself: 0 for a wrestler the project added.
    Red and Green always store four."""
    if assets.profile!='SLPM_656.02':return 4
    try:ds=original_descriptors(assets.text,number)
    except (ValueError,IndexError):return 4
    return ds[identity][10] if 0<=identity<len(ds) else 0


def deletable_attire(assets,number,identity):
    """(the attire that can be deleted, '') or (0, why not). Only the last attire, and only one the project
    added: the disc's own attires stay, and a wrestler keeps at least one."""
    if assets.profile!='SLPM_656.02':return 0,'Red and Green store a fixed set of attires per wrestler.'
    if number!=2000:return 0,'Attires are added to (and deleted from) normal-roster wrestlers only.'
    ds,rs=split(assets.text.read(number))
    if type(identity) is not int or not 0<=identity<len(ds):return 0,''
    if is_created_slot(ds[identity],rs):return 0,'Created-wrestler slots are reserved for the game.'
    count=ds[identity][10];own=original_attires(assets,number,identity)
    if count<=max(1,own):
        return 0,('The game\'s own attires cannot be deleted; only attires added in this project can.' if own else
                  'A wrestler keeps at least one attire. Delete the wrestler instead.')
    return count,''


def remove_attire(data,identity,restore=None,expected=None):
    """The database without wrestler ``identity``'s last attire: its record is dropped (later records move
    up) and the descriptor counts one attire less. ``restore``: the disc's descriptor of the wrestler, whose
    bytes come back when the wrestler is down to the disc's attires again."""
    ds,rs=split(data)
    if not 0<=identity<len(ds):raise ValueError('Select an existing wrestler.')
    d=bytearray(ds[identity]);count=d[10]
    if expected is not None and count!=expected:raise ValueError('The attire baseline has a different attire count.')
    if count<=1:raise ValueError('A wrestler keeps at least one attire.')
    slot=count-1;removed=struct.unpack_from('<H',d,2+slot*2)[0]
    d[10]=d[14]=slot;struct.pack_into('<H',d,2+slot*2,0)
    if restore is not None and restore[10]==slot:
        d[14]=restore[14];d[2+slot*2:4+slot*2]=restore[2+slot*2:4+slot*2]
    ds[identity]=bytes(d)
    if removed not in {struct.unpack_from('<H',x,2+k*2)[0] for x in ds for k in range(x[10])}:
        rs.pop(removed);moved=[]
        for x in ds:
            x=bytearray(x)
            for k in range(x[10]):
                index=struct.unpack_from('<H',x,2+k*2)[0]
                if index>removed:struct.pack_into('<H',x,2+k*2,index-1)
            moved.append(bytes(x))
        ds=moved
    return join(data,ds,rs)


def prepare_attire(assets,number,identity):
    """Delete the last attire of a normal-roster wrestler, if the project added it (the reverse of
    wrestler_additions' attire). Returns (archive changes, plan, the attire to show next)."""
    slot,reason=deletable_attire(assets,number,identity)
    if not slot:raise ValueError(reason or 'This attire cannot be deleted.')
    text=assets.text;files={};baselines={}

    def own(file):
        ds=original_descriptors(text,file)
        return ds[identity] if identity<len(ds) else None
    files[number]=remove_attire(text.read(number),identity,own(number))
    baselines[number]=remove_attire(defaults(text,number),identity,own(number),expected=slot)
    # The game modes took the attire along when it was added (stock wrestlers are synchronised by costume
    # index): they go back to their own count too.
    if identity<155:
        for mode in (2019,2020):
            current=text.read(mode);base=defaults(text,mode);disc=own(mode)
            keep=max(slot-1,disc[10] if disc is not None else 1);changed=False
            while True:
                ds,_=split(current)
                if identity>=len(ds) or ds[identity][10]<=keep:break
                count=ds[identity][10]
                current=remove_attire(current,identity,disc);base=remove_attire(base,identity,disc,expected=count);changed=True
            if changed:files[mode]=current;baselines[mode]=base
    changes=dict(text.replacements)
    for file,data in files.items():
        baseline=baselines[file];previous=changes.get(file-1)
        changes[file-1]=replace(prepare_replacement(text.document,file-1,data,'Match original','Delete added attire',text.game),
            asset_data=data,creation=(baseline,len(baseline),0),row_keys=getattr(previous,'row_keys',()))
    candidate=copy.copy(assets);candidate.text=copy.copy(text);candidate.text.install(changes)
    from koctool.model.wrestler_records import WrestlerRecords
    fresh=WrestlerRecords(candidate);target=(number,identity,slot-1)
    next(r for r in fresh.rows if (r.appearance.file,r.appearance.roster,r.appearance.costume)==target)
    return changes,build_archive(text.document,changes,text.game),target


def prepare(assets,number,identity):
    if not can_delete(assets,number,identity):raise ValueError('Only added normal-roster wrestlers can be deleted. Default wrestlers and created-wrestler slots are protected.')
    if assets.profile!='SLPM_656.02' and identity!=last_added(assets,number):
        # Red/Green number created wrestlers after the normal roster and load
        # saved normal records by position. Removing an earlier addition would
        # give later wrestlers another wrestler's saved record.
        raise ValueError(f'Red and Green can only delete the most recently added wrestler ({last_added(assets,number):04X}). '
                         'Delete later additions first; earlier IDs must not move.')
    text=assets.text;files={};baselines={}
    if assets.profile=='SLPM_656.02':
        files[number]=remove_modern(text.read(number),identity)
        baselines[number]=remove_modern(defaults(text,number),identity)
        before, before_records = split(text.read(number))
        after, after_records = split(files[number])
        expected = [i - (i > identity) for i, d in enumerate(before) if is_created_slot(d, before_records)]
        actual = [i for i, d in enumerate(after) if is_created_slot(d, after_records)]
        if actual != expected:
            raise ValueError('Deletion would alter the created-wrestler pool.')
    else:
        files[number],files[number+1]=remove_legacy(text.read(number),text.read(number+1),identity)
        baselines[number],baselines[number+1]=remove_legacy(defaults(text,number),defaults(text,number+1),identity)
    changes=dict(text.replacements)
    for file,data in files.items():
        baseline=baselines[file];previous=changes.get(file-1)
        changes[file-1]=replace(prepare_replacement(text.document,file-1,data,'Match original','Delete added wrestler',text.game),
            asset_data=data,creation=(baseline,len(baseline),0),row_keys=getattr(previous,'row_keys',()))
    candidate=copy.copy(assets);candidate.text=copy.copy(text);candidate.text.install(changes)
    from koctool.model.wrestler_records import WrestlerRecords
    WrestlerRecords(candidate)
    return changes,build_archive(text.document,changes,text.game),tuple(files)
