"""KOC2 roster and Edit Mode sample availability, without changing identities.

Roster: descriptor +0x10 is read at EE 117528 into the gate at 117DA8.
Samples: file1453 row +0x7C is read as a halfword at EE 170C40/170C54;
170DC4/170EB8 pass it to the shared unlock lookup, EE 116910.
"""
from dataclasses import dataclass
import struct
from koctool.model.edit_text_catalogue import TextRef
from koctool.model.edit_presets import read_records, string
from koctool.model.wrestler_records import II_BANKS

BANKS=((2000,'Regular roster'),(2006,'Edit Mode samples'),(2019,'Match Maker'),
       (2020,'Survival Road'),(2003,'Stored Match Maker copy'),
       (2005,'Stored Survival Road copy'),(2017,'Stored regular-roster copy'))

@dataclass(frozen=True)
class Row:
    id: int
    name: str
    promotion: str
    ref: TextRef
    appearance: object
    reserved: bool = False


def offset(catalogue,ref,data):
    if ref.kind!='wrestler_availability':raise ValueError('Invalid wrestler availability field.')
    if not catalogue.modern:
        from koctool.model.stable_records import StableRecords
        store=StableRecords(catalogue.source)
        bank=next((b for b in store.banks if b.file==ref.file),None)
        if bank is None:raise ValueError('Unknown wrestler bank.')
        counts,positions=store._legacy_positions(bank)
        if ref.extra:raise ValueError('Unknown wrestler availability array.')
        array=13
        if not 0<=ref.index<counts[array]:raise ValueError('Invalid wrestler ID.')
        return positions[array]+ref.index*4+2,2
    if ref.file==1453:
        p=ref.index*128+124
        if ref.index<0 or p+4>len(data) or struct.unpack_from('<H',data,p)[0]==9999:
            raise ValueError('Invalid sample-wrestler availability record.')
        return p,2
    if ref.file not in dict(BANKS) or ref.file==2006 or len(data)<16:
        raise ValueError('Unknown wrestler availability table.')
    count,total=struct.unpack_from('<2I',data)
    if len(data)!=16+count*64+total*0x8ED or not 0<=ref.index<count:
        raise ValueError('Invalid wrestler database layout.')
    return 16+ref.index*64+16,1


def read_field(catalogue,ref):
    data=catalogue.source.read(ref.file);p,size=offset(catalogue,ref,data)
    return int.from_bytes(data[p:p+size],'little')


def write_field(catalogue,ref,value,data):
    p,size=offset(catalogue,ref,data)
    if catalogue.modern and ref.file==2000 and ref.kind=='wrestler_availability' and value!=25:
        from koctool.archive.file_types import decoded_entry
        original=decoded_entry(catalogue.source.original_document,1999)
        count=struct.unpack_from('<I',original)[0]
        if ref.index<count and original[16+ref.index*64+16]==25:
            raise ValueError('This wrestler is the Original Wrestler Edit base. Keep its original value 25; '
                             'hiding it or changing that value makes Edit Mode freeze.')
    if type(value) is not int or not 0<=value<(1<<(size*8)):
        raise ValueError('Invalid wrestler availability value.')
    from koctool.model.availability_values import valid_flag
    if not valid_flag(catalogue.assets.profile,value,size,existing=(catalogue.read(ref),catalogue.default(ref))):
        raise ValueError("Choose an existing availability value or this wrestler's original game unlock.")
    if catalogue.modern and ref.file!=1453:
        count=struct.unpack_from('<I',data)[0]
        record=struct.unpack_from('<H',data,16+ref.index*64+2)[0]
        start=16+count*64+record*0x8ED
        if not string(data[start+4:start+19]) and not string(data[start+19:start+40]):
            raise ValueError('This is an empty custom-wrestler slot. Create its wrestler in the game first.')
    result=bytearray(data);result[p:p+size]=value.to_bytes(size,'little')
    return bytes(result)


def restore_edit_base(data,original):
    """Repair a missing native base marker without changing the wrestler's profile."""
    count=struct.unpack_from('<I',data)[0]
    if any(data[16+i*64+16]==25 for i in range(count)):return data
    native_count=struct.unpack_from('<I',original)[0]
    bases=[i for i in range(native_count) if original[16+i*64+16]==25]
    if len(bases)!=1 or bases[0]>=count:return data
    result=bytearray(data);result[16+bases[0]*64+16]=25
    return bytes(result)


def rows(catalogue,bank):
    if not catalogue.modern:
        from koctool.model.stable_records import StableRecords
        store=StableRecords(catalogue.source);native=next(b for b in store.banks if b.file==bank)
        names=store.stables(native);data=catalogue.source.read(bank)
        appearances={}
        for a in read_records(catalogue.assets.profile,bank,data,catalogue.source.read(bank+1)):
            appearances.setdefault(a.roster,a)
        return tuple(Row(m.id,m.name or 'Empty custom slot',names[m.stable].name,
            TextRef('wrestler_availability',bank,m.id),appearances.get(m.id),not m.name.strip()) for m in store.members(native))
    if bank not in dict(BANKS):raise ValueError('Unknown KOC2 roster.')
    data=catalogue.source.read(bank);count,total=struct.unpack_from('<2I',data)
    if len(data)!=16+count*64+total*0x8ED:raise ValueError('Invalid wrestler database layout.')
    appearances={r.offset:r for r in read_records('SLPM_656.02',bank,data)}
    start=16+count*64;result=[]
    names=catalogue.source.read(II_BANKS[bank][1])
    promotions=[string(names[p:p+37]) for p in range(16,len(names),40)]
    menu=catalogue.source.read(1453) if bank==2006 else None
    for i in range(count):
        p=16+i*64;record=struct.unpack_from('<H',data,p+2)[0]
        if record>=total:raise ValueError('Wrestler appearance is outside the database.')
        appearance=appearances.get(start+record*0x8ED+0xA8)
        name=appearance.name if appearance else ''
        stable=data[p+11];promotion=promotions[stable] if stable<len(promotions) else f'{stable:04X}'
        ref=TextRef('wrestler_availability',bank,i)
        if menu is not None:
            q=i*128
            if q+128>len(menu):raise ValueError('Sample-wrestler menu is truncated.')
            flag,group=struct.unpack_from('<2H',menu,q+124)
            if flag==9999:break
            name=string(menu[q:q+40]) or name
            promotion=('Templates','Sample wrestlers','Sample fighters')[group] if group<3 else f'Group {group:04X}'
            ref=TextRef('wrestler_availability',1453,i)
        result.append(Row(i,name or 'Empty custom slot',promotion,ref,appearance,not name.strip()))
    return tuple(result)


def banks(catalogue):
    if catalogue.modern:return BANKS
    from koctool.model.stable_records import StableRecords
    return tuple((b.file,b.label) for b in StableRecords(catalogue.source).banks)


def state(flag,modern=True):
    if modern:return 1 if flag in (0,1) else 0 if flag in (2,3,5) else -1
    from koctool.model.part_availability import state as part_state
    return part_state(1,flag,False)

def label(flag,modern=True):return {1:'Available',0:'Hidden',-1:'Unlockable'}[state(flag,modern)]

def mark(flag,modern=True):return {1:'\u2611',0:'\u2610',-1:'\u25a3'}[state(flag,modern)]

def flag_text(flag,modern=True):return f'{label(flag,modern)} ({flag:04X})'
